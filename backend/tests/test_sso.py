"""OIDC single sign-on against a fake identity provider (real RSA signatures, mocked HTTP)."""
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.main import app
from app.routers import auth as auth_router
from app.services import oidc
from tests.test_flow import login

ISS = "https://idp.test"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = {**jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True), "kid": "k1", "use": "sig", "alg": "RS256"}


class FakeIdP:
    def __init__(self):
        self.next_claims, self.tweak, self.codes, self.token_requests = {}, {}, {}, []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == f"{ISS}/.well-known/openid-configuration":
            return httpx.Response(200, json={"issuer": ISS, "authorization_endpoint": f"{ISS}/authorize",
                                             "token_endpoint": f"{ISS}/token", "jwks_uri": f"{ISS}/jwks"})
        if url == f"{ISS}/jwks":
            return httpx.Response(200, json={"keys": [JWK]})
        if url == f"{ISS}/token":
            form = parse_qs(request.content.decode())
            self.token_requests.append(form)
            claims = self.codes.pop(form["code"][0], None)
            if claims is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            t = self.tweak
            body = {"iss": ISS, "aud": "client-1", "iat": int(time.time()), "exp": int(time.time()) + 300, **claims}
            body.update(t.get("claims", {}))
            token = jwt.encode(body, t.get("key", KEY), algorithm=t.get("alg", "RS256"), headers={"kid": "k1"})
            return httpx.Response(200, json={"id_token": token, "access_token": "at", "token_type": "Bearer"})
        return httpx.Response(404)


@pytest.fixture
def idp(monkeypatch):
    fake = FakeIdP()
    real = httpx.AsyncClient
    monkeypatch.setattr(oidc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(fake.handler), **kw))
    oidc._discovery.clear(); oidc._jwks.clear()
    for k, v in {"SSO_PROVIDERS": "acme,broken", "SSO_ACME_ISSUER": ISS, "SSO_ACME_CLIENT_ID": "client-1",
                 "SSO_ACME_CLIENT_SECRET": "secret", "SSO_ACME_LABEL": "Acme SSO", "SSO_ACME_TEAM_CLAIM": "department",
                 "SSO_ACME_ADMIN_GROUPS": "aalai-admins", "SSO_ACME_MANAGER_GROUPS": "aalai-managers",
                 "SSO_BROKEN_ISSUER": ISS}.items():
        monkeypatch.setenv(k, v)
    return fake


def sign_in(c, idp, claims, next_path="/progress", state=None):
    """Run the browser side of the flow; returns the final redirect URL from the callback."""
    r = c.get("/api/v1/auth/sso/acme/start", params={"next": next_path}, follow_redirects=False)
    assert r.status_code == 302, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"][0].endswith("/api/v1/auth/sso/acme/callback")
    idp.codes["code-1"] = {"nonce": q["nonce"][0], **claims}
    cb = c.get("/api/v1/auth/sso/acme/callback", params={"code": "code-1", "state": state or q["state"][0]},
               follow_redirects=False)
    assert cb.status_code == 302
    return cb.headers["location"]


def exchange(c, location):
    ticket = location.split("#ticket=")[1]
    return c.post("/api/v1/auth/sso/exchange", json={"ticket": ticket})


def error_of(location):
    return parse_qs(urlparse(location).query).get("sso_error", [None])[0]


def test_providers_listed(idp):
    with TestClient(app) as c:
        d = c.get("/api/v1/auth/sso/providers").json()["data"]
        assert d["providers"] == [{"id": "acme", "label": "Acme SSO", "type": "oidc", "start_url": "/api/v1/auth/sso/acme/start"}]  # incomplete one skipped
        assert d["password_login"] is True


def test_new_user_is_provisioned_and_ticket_is_single_use(idp):
    with TestClient(app) as c:
        loc = sign_in(c, idp, {"sub": "u-100", "email": "Priya@Acme.test", "email_verified": True, "name": "Priya N",
                               "department": "Retail Banking", "groups": ["aalai-managers"]})
        assert "/sso/callback#ticket=" in loc and "token" not in loc.split("#")[0]
        r = exchange(c, loc).json()["data"]
        assert r["next"] == "/progress" and r["user"]["email"] == "priya@acme.test"
        assert r["user"]["role"] == "manager" and r["user"]["team"] == "Retail Banking" and r["user"]["name"] == "Priya N"
        me = c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r['token']}"}).json()["data"]
        assert me["id"] == r["user"]["id"]
        assert exchange(c, loc).status_code == 400  # replay
        assert idp.token_requests[-1]["code_verifier"][0] and idp.token_requests[-1]["client_secret"] == ["secret"]
        # second login: same account via the stored identity; groups changed -> role follows the IdP
        loc2 = sign_in(c, idp, {"sub": "u-100", "email": "priya@acme.test", "email_verified": True, "groups": []})
        again = exchange(c, loc2).json()["data"]["user"]
        assert again["id"] == r["user"]["id"] and again["role"] == "learner"
        # an SSO-only account has no password
        assert c.post("/api/v1/auth/login", json={"email": "priya@acme.test", "password": ""}).status_code == 401


def test_existing_account_linking_requires_verified_email(idp):
    with TestClient(app) as c:
        existing = c.get("/api/v1/auth/me", headers=login(c, "kavya@aalai.local", "learner123")).json()["data"]
        loc = sign_in(c, idp, {"sub": "attacker", "email": "kavya@aalai.local", "email_verified": False})
        assert error_of(loc) == "email_not_verified"
        loc = sign_in(c, idp, {"sub": "kavya-sub", "email": "kavya@aalai.local", "email_verified": True})
        assert exchange(c, loc).json()["data"]["user"]["id"] == existing["id"]


@pytest.mark.parametrize("tweak,code", [
    ({"claims": {"aud": "someone-else"}}, "invalid_token"),
    ({"claims": {"iss": "https://evil.test"}}, "invalid_token"),
    ({"claims": {"nonce": "replayed"}}, "invalid_token"),
    ({"claims": {"exp": int(time.time()) - 3600}}, "invalid_token"),
    ({"key": OTHER_KEY}, "invalid_token"),
    ({"alg": "HS256", "key": "secret"}, "invalid_token"),
])
def test_bad_id_tokens_are_rejected(idp, tweak, code):
    idp.tweak = tweak
    with TestClient(app) as c:
        loc = sign_in(c, idp, {"sub": "x1", "email": "x1@acme.test", "email_verified": True})
        assert error_of(loc) == code and "#ticket=" not in loc


def test_forged_state_open_redirect_and_missing_cookie(idp):
    with TestClient(app) as c:
        assert error_of(sign_in(c, idp, {"sub": "x2", "email": "x2@acme.test"}, state="forged")) == "invalid_state"
        loc = sign_in(c, idp, {"sub": "x3", "email": "x3@acme.test", "email_verified": True}, next_path="//evil.test/x")
        assert exchange(c, loc).json()["data"]["next"] == "/"
    with TestClient(app) as fresh:  # callback without the flow cookie (e.g. CSRF login attempt)
        r = fresh.get("/api/v1/auth/sso/acme/callback", params={"code": "c", "state": "s"}, follow_redirects=False)
        assert error_of(r.headers["location"]) == "session_expired"
        r = fresh.get("/api/v1/auth/sso/acme/callback", params={"error": "access_denied"}, follow_redirects=False)
        assert error_of(r.headers["location"]) == "session_expired"
        assert fresh.get("/api/v1/auth/sso/nope/start", follow_redirects=False).status_code == 404


def test_domain_allowlist_role_mapping_and_no_provisioning(idp, monkeypatch):
    monkeypatch.setenv("SSO_ACME_ALLOWED_DOMAINS", "acme.test")
    with TestClient(app) as c:
        assert error_of(sign_in(c, idp, {"sub": "g1", "email": "g1@gmail.com", "email_verified": True})) == "domain_not_allowed"
        loc = sign_in(c, idp, {"sub": "a1", "email": "boss@acme.test", "email_verified": True, "groups": ["aalai-admins"]})
        assert exchange(c, loc).json()["data"]["user"]["role"] == "admin"
    monkeypatch.setenv("SSO_ACME_AUTO_PROVISION", "false")
    with TestClient(app) as c:
        assert error_of(sign_in(c, idp, {"sub": "n1", "email": "new@acme.test", "email_verified": True})) == "no_account"


def test_password_login_can_be_disabled(monkeypatch):
    monkeypatch.setattr(auth_router, "settings", replace(auth_router.settings, password_login=False))
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/login", json={"email": "learner@aalai.local", "password": "learner123"})
        assert r.status_code == 403 and r.json()["code"] == "SSO_REQUIRED"
        assert c.post("/api/v1/auth/login", json={"email": "admin@aalai.local", "password": "admin123"}).status_code == 200
        assert c.post("/api/v1/auth/register", json={"email": "z@z.test", "name": "Z", "password": "secret1"}).status_code == 403


def test_provider_presets():
    ps = oidc.load_providers({"SSO_PROVIDERS": "google,microsoft,okta",
                              "SSO_GOOGLE_CLIENT_ID": "g", "SSO_GOOGLE_CLIENT_SECRET": "s",
                              "SSO_MICROSOFT_TENANT": "contoso-tenant", "SSO_MICROSOFT_CLIENT_ID": "m", "SSO_MICROSOFT_CLIENT_SECRET": "s",
                              "SSO_OKTA_CLIENT_ID": "o", "SSO_OKTA_CLIENT_SECRET": "s"})  # okta: no issuer -> skipped
    assert set(ps) == {"google", "microsoft"}
    assert ps["google"].issuer == "https://accounts.google.com"
    assert ps["microsoft"].issuer == "https://login.microsoftonline.com/contoso-tenant/v2.0"
    assert "microsoft" not in oidc.load_providers({"SSO_PROVIDERS": "microsoft", "SSO_MICROSOFT_CLIENT_ID": "m",
                                                   "SSO_MICROSOFT_CLIENT_SECRET": "s"})  # tenant required

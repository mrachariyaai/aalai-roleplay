"""OpenID Connect single sign-on (authorization code flow with PKCE).

Providers are configured with environment variables, one block per provider:

    SSO_PROVIDERS=google,microsoft,okta
    SSO_GOOGLE_CLIENT_ID=...            SSO_GOOGLE_CLIENT_SECRET=...
    SSO_MICROSOFT_TENANT=<tenant id>    SSO_MICROSOFT_CLIENT_ID=...  SSO_MICROSOFT_CLIENT_SECRET=...
    SSO_OKTA_ISSUER=https://acme.okta.com/oauth2/default  SSO_OKTA_CLIENT_ID=...  SSO_OKTA_CLIENT_SECRET=...

Optional per provider: _LABEL, _SCOPES, _ALLOWED_DOMAINS, _AUTO_PROVISION, _DEFAULT_TEAM, _TEAM_CLAIM,
_GROUPS_CLAIM, _ADMIN_GROUPS, _MANAGER_GROUPS, _TRUST_EMAIL.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
import jwt

PRESETS: dict[str, dict[str, str]] = {
    "google": {"label": "Google", "issuer": "https://accounts.google.com"},
    "microsoft": {"label": "Microsoft", "issuer": "https://login.microsoftonline.com/{tenant}/v2.0"},
    "okta": {"label": "Okta"},
    "auth0": {"label": "Auth0"},
    "keycloak": {"label": "Keycloak"},
}
ALLOWED_ALGS = ["RS256", "RS384", "RS512", "PS256", "ES256", "ES384"]
CACHE_TTL = 3600


class SSOError(Exception):
    """A sign-in failure with a short code that is safe to show the user."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _csv(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


def _flag(v: str, default: bool) -> bool:
    return default if v == "" else v.lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    issuer: str
    client_id: str
    client_secret: str
    scopes: str = "openid email profile"
    allowed_domains: list[str] = field(default_factory=list)
    auto_provision: bool = True
    default_team: str = "General"
    team_claim: str = ""
    groups_claim: str = "groups"
    admin_groups: list[str] = field(default_factory=list)
    manager_groups: list[str] = field(default_factory=list)
    # Link an IdP login to an existing account with the same email even when the IdP does not
    # assert email_verified. Only enable for IdPs whose email addresses users cannot edit.
    trust_email: bool = False

    @property
    def maps_roles(self) -> bool:
        return bool(self.admin_groups or self.manager_groups)


def load_providers(env: Optional[dict[str, str]] = None) -> dict[str, Provider]:
    """Read enabled providers from the environment. Incomplete blocks are skipped."""
    env = dict(os.environ if env is None else env)
    out: dict[str, Provider] = {}
    for pid in _csv(env.get("SSO_PROVIDERS", "").lower()):
        if not pid.isidentifier():
            continue
        g = lambda k, d="": env.get(f"SSO_{pid.upper()}_{k}", d).strip()  # noqa: E731
        preset = PRESETS.get(pid, {})
        issuer = g("ISSUER") or preset.get("issuer", "")
        if "{tenant}" in issuer:
            issuer = issuer.replace("{tenant}", g("TENANT"))
        if not (issuer and g("CLIENT_ID") and g("CLIENT_SECRET")) or issuer.endswith("//v2.0"):
            continue
        out[pid] = Provider(
            id=pid, label=g("LABEL") or preset.get("label", pid.title()), issuer=issuer.rstrip("/"),
            client_id=g("CLIENT_ID"), client_secret=g("CLIENT_SECRET"), scopes=g("SCOPES") or "openid email profile",
            allowed_domains=[d.lower().lstrip("@") for d in _csv(g("ALLOWED_DOMAINS"))],
            auto_provision=_flag(g("AUTO_PROVISION"), True), default_team=g("DEFAULT_TEAM") or "General",
            team_claim=g("TEAM_CLAIM"), groups_claim=g("GROUPS_CLAIM") or "groups",
            admin_groups=_csv(g("ADMIN_GROUPS")), manager_groups=_csv(g("MANAGER_GROUPS")),
            trust_email=_flag(g("TRUST_EMAIL"), False),
        )
    return out


# ----------------------------------------------------------------------------- discovery & keys
_discovery: dict[str, tuple[float, dict[str, Any]]] = {}
_jwks: dict[str, tuple[float, dict[str, Any]]] = {}


async def _get_json(url: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(url)
    if r.status_code != 200:
        raise SSOError("idp_unavailable", f"Identity provider returned HTTP {r.status_code}")
    return r.json()


async def discovery(p: Provider) -> dict[str, Any]:
    hit = _discovery.get(p.issuer)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        doc = await _get_json(f"{p.issuer}/.well-known/openid-configuration")
    except httpx.HTTPError:
        raise SSOError("idp_unavailable", "Could not reach the identity provider")
    for k in ("authorization_endpoint", "token_endpoint", "jwks_uri", "issuer"):
        if not doc.get(k):
            raise SSOError("idp_misconfigured", f"Identity provider discovery is missing {k}")
    _discovery[p.issuer] = (time.time(), doc)
    return doc


async def _signing_key(jwks_uri: str, kid: Optional[str]) -> jwt.PyJWK:
    for attempt in range(2):  # refetch once when the key was rotated
        hit = _jwks.get(jwks_uri)
        if attempt or not hit or time.time() - hit[0] > CACHE_TTL:
            try:
                _jwks[jwks_uri] = hit = (time.time(), await _get_json(jwks_uri))
            except httpx.HTTPError:
                raise SSOError("idp_unavailable", "Could not fetch the identity provider's signing keys")
        keys = [k for k in hit[1].get("keys", []) if k.get("use", "sig") == "sig"]
        match = [k for k in keys if kid is None or k.get("kid") == kid]
        if match:
            return jwt.PyJWK(match[0])
    raise SSOError("invalid_token", "ID token was signed with an unknown key")


# ----------------------------------------------------------------------------- the flow
def new_flow() -> dict[str, str]:
    """state (CSRF), nonce (replay) and a PKCE verifier/challenge pair."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return {"state": secrets.token_urlsafe(24), "nonce": secrets.token_urlsafe(24),
            "verifier": verifier, "challenge": challenge}


async def authorize_url(p: Provider, redirect_uri: str, flow: dict[str, str]) -> str:
    doc = await discovery(p)
    q = {"response_type": "code", "client_id": p.client_id, "redirect_uri": redirect_uri, "scope": p.scopes,
         "state": flow["state"], "nonce": flow["nonce"], "code_challenge": flow["challenge"],
         "code_challenge_method": "S256", "prompt": "select_account"}
    sep = "&" if "?" in doc["authorization_endpoint"] else "?"
    return f"{doc['authorization_endpoint']}{sep}{urlencode(q)}"


async def exchange_code(p: Provider, code: str, redirect_uri: str, verifier: str) -> dict[str, Any]:
    doc = await discovery(p)
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
            "client_id": p.client_id, "client_secret": p.client_secret, "code_verifier": verifier}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(doc["token_endpoint"], data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError:
        raise SSOError("idp_unavailable", "Could not reach the identity provider")
    if r.status_code != 200:
        raise SSOError("token_exchange_failed", "The identity provider rejected the sign-in code")
    tokens = r.json()
    if not tokens.get("id_token"):
        raise SSOError("token_exchange_failed", "The identity provider did not return an ID token")
    return tokens


async def validate_id_token(p: Provider, id_token: str, nonce: str) -> dict[str, Any]:
    """Verify signature, issuer, audience, expiry and nonce; return the claims."""
    doc = await discovery(p)
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError:
        raise SSOError("invalid_token", "Malformed ID token")
    if header.get("alg") not in ALLOWED_ALGS:
        raise SSOError("invalid_token", "ID token uses an unsupported algorithm")
    key = await _signing_key(doc["jwks_uri"], header.get("kid"))
    try:
        claims = jwt.decode(id_token, key.key, algorithms=[header["alg"]], audience=p.client_id,
                            options={"require": ["exp", "iat", "iss", "sub", "aud"]}, leeway=60)
    except jwt.PyJWTError as e:
        raise SSOError("invalid_token", f"ID token rejected: {e.__class__.__name__}")
    expected = doc["issuer"]
    if "{tenantid}" in expected:  # Microsoft multi-tenant discovery documents
        expected = expected.replace("{tenantid}", str(claims.get("tid", "")))
    if claims["iss"] != expected:
        raise SSOError("invalid_token", "ID token issuer does not match")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SSOError("invalid_token", "ID token nonce does not match")
    if isinstance(claims["aud"], list) and len(claims["aud"]) > 1 and claims.get("azp") != p.client_id:
        raise SSOError("invalid_token", "ID token was issued to another client")
    return claims


def email_of(claims: dict[str, Any]) -> str:
    return str(claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "").strip().lower()


def email_verified(p: Provider, claims: dict[str, Any]) -> bool:
    v = claims.get("email_verified")
    return v is True or str(v).lower() == "true" or p.trust_email


def groups_of(p: Provider, claims: dict[str, Any]) -> set[str]:
    g = claims.get(p.groups_claim) or []
    return {str(x) for x in (g if isinstance(g, list) else [g])}


def role_for(p: Provider, claims: dict[str, Any]) -> Optional[str]:
    """Role from IdP groups, or None when this provider does not map roles."""
    if not p.maps_roles:
        return None
    groups = groups_of(p, claims)
    if groups & set(p.admin_groups):
        return "admin"
    if groups & set(p.manager_groups):
        return "manager"
    return "learner"

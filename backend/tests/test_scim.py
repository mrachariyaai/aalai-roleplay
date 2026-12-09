"""SCIM 2.0 provisioning: Okta- and Entra-style payloads, filters, deactivation, group→role mapping."""
import dataclasses
import uuid

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.routers import scim as scim_router

S = "/scim/v2"


def login(c, email, pw):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def admin(c):
    return login(c, "admin@aalai.local", "admin123")


@pytest.fixture(scope="module")
def tok(c, admin):
    r = c.post("/api/v1/admin/identity/scim-tokens", json={"name": "okta"}, headers=admin)
    assert r.status_code == 200, r.text
    secret = r.json()["data"]["token"]
    assert secret.startswith("scim_")
    return {"Authorization": f"Bearer {secret}"}


def email():
    return f"u{uuid.uuid4().hex[:8]}@corp.test"


def okta_user(mail, active=True):
    return {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "userName": mail,
            "name": {"givenName": "Ravi", "familyName": "Kumar"},
            "emails": [{"primary": True, "value": mail, "type": "work"}], "active": active,
            "externalId": "00u" + mail[:6], "password": "ignored-Pw1!"}


def test_auth_required(c, admin):
    assert c.get(f"{S}/Users").status_code == 401
    r = c.get(f"{S}/Users", headers={"Authorization": "Bearer scim_wrong"})
    assert r.status_code == 401
    assert r.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    assert r.headers["content-type"].startswith("application/scim+json")
    # a normal user JWT is not a SCIM token
    assert c.get(f"{S}/Users", headers=admin).status_code == 401
    # only admins manage tokens
    learner = login(c, "learner@aalai.local", "learner123")
    assert c.post("/api/v1/admin/identity/scim-tokens", json={"name": "x"}, headers=learner).status_code == 403


def test_revoked_token(c, admin):
    r = c.post("/api/v1/admin/identity/scim-tokens", json={"name": "temp"}, headers=admin).json()["data"]
    h = {"Authorization": f"Bearer {r['token']}"}
    assert c.get(f"{S}/Users", headers=h).status_code == 200
    c.delete(f"/api/v1/admin/identity/scim-tokens/{r['id']}", headers=admin)
    assert c.get(f"{S}/Users", headers=h).status_code == 401
    ov = c.get("/api/v1/admin/identity", headers=admin).json()["data"]
    t = next(x for x in ov["scim"]["tokens"] if x["id"] == r["id"])
    assert t["revoked"] and t["last_used_at"] and "token" not in t
    assert ov["scim"]["base_url"].endswith("/scim/v2")


def test_discovery(c):
    assert c.get(f"{S}/ServiceProviderConfig").json()["patch"]["supported"] is True
    assert {r["id"] for r in c.get(f"{S}/ResourceTypes").json()["Resources"]} == {"User", "Group"}
    assert len(c.get(f"{S}/Schemas").json()["Resources"]) == 3


def test_okta_lifecycle(c, tok):
    mail = email()
    # Okta first checks whether the user exists
    r = c.get(f'{S}/Users', params={"filter": f'userName eq "{mail.upper()}"', "startIndex": 1, "count": 100}, headers=tok)
    assert r.json()["totalResults"] == 0 and r.json()["Resources"] == []
    r = c.post(f"{S}/Users", json=okta_user(mail), headers=tok)
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["userName"] == mail and u["active"] is True and u["name"]["givenName"] == "Ravi"
    assert r.headers["location"].endswith(f"/Users/{u['id']}")
    assert c.post(f"{S}/Users", json=okta_user(mail), headers=tok).json()["scimType"] == "uniqueness"
    r = c.get(f'{S}/Users', params={"filter": f'userName eq "{mail}"'}, headers=tok).json()
    assert r["totalResults"] == 1 and r["Resources"][0]["id"] == u["id"]
    # Okta deactivation: PATCH with path-less value
    r = c.patch(f"{S}/Users/{u['id']}", headers=tok, json={
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
        "Operations": [{"op": "replace", "value": {"active": False}}]})
    assert r.status_code == 200 and r.json()["active"] is False
    # Okta PUT on profile change
    body = okta_user(mail, active=True) | {"name": {"givenName": "Ravi", "familyName": "Sharma"}}
    r = c.put(f"{S}/Users/{u['id']}", json=body, headers=tok)
    assert r.json()["displayName"] == "Ravi Sharma" and r.json()["active"] is True


def test_entra_patch_and_department(c, tok):
    mail = email()
    u = c.post(f"{S}/Users", headers=tok, json={
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User",
                    "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"],
        "externalId": "ravi", "userName": mail, "active": True, "displayName": "Ravi K",
        "emails": [{"primary": True, "type": "work", "value": mail}],
        "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User": {"department": "Collections"}}).json()
    assert u["urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"]["department"] == "Collections"
    r = c.get(f'{S}/Users', params={"filter": 'externalId eq "ravi"'}, headers=tok).json()
    assert r["totalResults"] == 1
    # Entra sends booleans as strings, and capitalised op names
    r = c.patch(f"{S}/Users/{u['id']}", headers=tok, json={
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
        "Operations": [{"op": "Replace", "path": "active", "value": "False"},
                       {"op": "Replace", "path": "displayName", "value": "Ravi Kumar"},
                       {"op": "Add", "path": "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department",
                        "value": "Sales"},
                       {"op": "Replace", "path": "title", "value": "ignored"},
                       {"op": "Replace", "path": 'emails[type eq "work"].value', "value": mail.upper()}]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["active"] is False and d["displayName"] == "Ravi Kumar" and d["userName"] == mail
    assert d["urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"]["department"] == "Sales"
    assert c.patch(f"{S}/Users/{u['id']}", headers=tok, json={"Operations": [{"op": "move"}]}).status_code == 400


def test_deactivation_blocks_sign_in(c, tok, admin):
    mail = email()
    u = c.post(f"{S}/Users", json=okta_user(mail), headers=tok).json()
    # give the account a password so we can check the login path (normally they'd use SSO)
    from sqlmodel import Session
    from app.db import engine
    from app.models import User
    from app.security import hash_password
    with Session(engine) as db:
        row = db.get(User, u["id"])
        row.password_hash = hash_password("pw-123456")
        db.add(row)
        db.commit()
    h = login(c, mail, "pw-123456")
    assert c.get("/api/v1/auth/me", headers=h).status_code == 200
    c.patch(f"{S}/Users/{u['id']}", headers=tok, json={"Operations": [{"op": "replace", "path": "active", "value": False}]})
    assert c.get("/api/v1/auth/me", headers=h).status_code == 401  # existing token stops working
    r = c.post("/api/v1/auth/login", json={"email": mail, "password": "pw-123456"})
    assert r.status_code == 403 and r.json()["code"] == "ACCOUNT_DEACTIVATED"
    # DELETE hides the user from SCIM and from the admin list; a later POST revives the same account
    assert c.delete(f"{S}/Users/{u['id']}", headers=tok).status_code == 204
    assert c.get(f"{S}/Users/{u['id']}", headers=tok).status_code == 404
    assert u["id"] not in {x["id"] for x in c.get("/api/v1/auth/users", headers=admin).json()["data"]}
    again = c.post(f"{S}/Users", json=okta_user(mail), headers=tok)
    assert again.status_code == 201 and again.json()["id"] == u["id"] and again.json()["active"] is True


def test_existing_local_account_conflict(c, tok):
    r = c.post(f"{S}/Users", json=okta_user("learner@aalai.local"), headers=tok)
    assert r.status_code == 409


def test_groups_and_roles(c, tok, monkeypatch):
    monkeypatch.setattr(scim_router, "settings", dataclasses.replace(
        config.settings, scim_admin_groups=("aalai-admins",), scim_manager_groups=("Sales Managers",)))
    a = c.post(f"{S}/Users", json=okta_user(email()), headers=tok).json()
    b = c.post(f"{S}/Users", json=okta_user(email()), headers=tok).json()
    adm = login(c, "admin@aalai.local", "admin123")

    def roles():
        return {x["id"]: x["role"] for x in c.get("/api/v1/auth/users", headers=adm).json()["data"]}

    # Okta: create the group with members
    g = c.post(f"{S}/Groups", headers=tok, json={
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:Group"], "displayName": "Sales Managers",
        "members": [{"value": a["id"], "display": "a"}]})
    assert g.status_code == 201, g.text
    gid = g.json()["id"]
    assert roles()[a["id"]] == "manager" and roles()[b["id"]] == "learner"
    assert c.post(f"{S}/Groups", headers=tok, json={"displayName": "Sales Managers"}).status_code == 409

    # Entra: add member
    r = c.patch(f"{S}/Groups/{gid}", headers=tok, json={
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
        "Operations": [{"op": "Add", "path": "members", "value": [{"value": b["id"]}]}]})
    assert r.status_code == 204
    assert roles()[b["id"]] == "manager"
    # Entra: remove with a value list
    c.patch(f"{S}/Groups/{gid}", headers=tok, json={
        "Operations": [{"op": "Remove", "path": "members", "value": [{"value": a["id"]}]}]})
    assert roles()[a["id"]] == "learner"
    # Okta: remove with a filter path
    c.patch(f"{S}/Groups/{gid}", headers=tok, json={
        "Operations": [{"op": "remove", "path": f'members[value eq "{b["id"]}"]'}]})
    assert roles()[b["id"]] == "learner"
    # Okta: replace members + rename to the admin group
    c.patch(f"{S}/Groups/{gid}", headers=tok, json={
        "Operations": [{"op": "replace", "value": {"id": gid, "displayName": "aalai-admins"}},
                       {"op": "replace", "path": "members", "value": [{"value": a["id"]}]}]})
    assert roles()[a["id"]] == "admin"
    got = c.get(f"{S}/Groups/{gid}", headers=tok).json()
    assert got["displayName"] == "aalai-admins" and [m["value"] for m in got["members"]] == [a["id"]]
    assert "members" not in c.get(f"{S}/Groups", params={"excludedAttributes": "members"}, headers=tok).json()["Resources"][0]
    assert c.get(f"{S}/Groups", params={"filter": 'displayName eq "aalai-admins"'}, headers=tok).json()["totalResults"] == 1
    user = c.get(f"{S}/Users/{a['id']}", headers=tok).json()
    assert user["groups"][0]["display"] == "aalai-admins"
    # unknown members are rejected
    bad = c.patch(f"{S}/Groups/{gid}", headers=tok, json={
        "Operations": [{"op": "add", "path": "members", "value": [{"value": "usr_nope"}]}]})
    assert bad.status_code == 400
    # deleting the group drops the role
    assert c.delete(f"{S}/Groups/{gid}", headers=tok).status_code == 204
    assert roles()[a["id"]] == "learner"
    assert c.get(f"{S}/Groups/{gid}", headers=tok).status_code == 404


def test_paging_and_bad_filter(c, tok):
    r = c.get(f"{S}/Users", params={"startIndex": 2, "count": 1}, headers=tok).json()
    assert r["startIndex"] == 2 and r["itemsPerPage"] == 1 and r["totalResults"] >= 3
    r = c.get(f"{S}/Users", params={"filter": 'name.familyName co "x"'}, headers=tok)
    assert r.status_code == 400 and r.json()["scimType"] == "invalidFilter"


def test_admin_can_deactivate_but_not_self(c, admin):
    users = c.get("/api/v1/auth/users", headers=admin).json()["data"]
    me = next(u for u in users if u["email"] == "admin@aalai.local")
    assert c.patch(f"/api/v1/auth/users/{me['id']}", json={"active": False}, headers=admin).status_code == 400

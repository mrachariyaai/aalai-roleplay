"""SCIM 2.0 provisioning (RFC 7643/7644): Users and Groups, for Okta, Microsoft Entra ID, OneLogin, JumpCloud...

Base URL: <PUBLIC_BASE_URL>/scim/v2 — authenticate with a bearer token created by an admin (Identity page).
Deleting a user deactivates the account and hides it from SCIM; their practice history is kept for audit.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlmodel import Session, select

from .. import audit
from ..config import LANGUAGES, settings
from ..db import get_db
from ..models import Role, ScimGroup, ScimGroupMember, ScimToken, User, utcnow

router = APIRouter(prefix="/scim/v2", tags=["scim"])

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
PATCH_OP = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"
MEDIA = "application/scim+json"
MAX_COUNT = 200


class ScimError(Exception):
    def __init__(self, status: int, detail: str, scim_type: Optional[str] = None):
        self.status, self.detail, self.scim_type = status, detail, scim_type


def scim_error_response(_: Request, e: ScimError) -> JSONResponse:
    body = {"schemas": [ERROR], "status": str(e.status), "detail": e.detail}
    if e.scim_type:
        body["scimType"] = e.scim_type
    return JSONResponse(body, status_code=e.status, media_type=MEDIA)


def _json(data: Any, status: int = 200, location: Optional[str] = None) -> JSONResponse:
    headers = {"Location": location} if location else None
    return JSONResponse(data, status_code=status, media_type=MEDIA, headers=headers)


def scim_auth(request: Request, db: Session = Depends(get_db)) -> ScimToken:
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    t = db.exec(select(ScimToken).where(ScimToken.token_hash == hashlib.sha256(token.encode()).hexdigest())).first() if token else None
    if not t or t.revoked:
        raise ScimError(401, "Invalid or missing SCIM bearer token")
    t.last_used_at = utcnow()
    db.add(t)
    db.commit()
    return t


def _base(request: Request) -> str:
    return (settings.public_base_url or str(request.base_url).rstrip("/")) + "/scim/v2"


async def _body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        raise ScimError(400, "Request body must be JSON", "invalidSyntax")
    if not isinstance(data, dict):
        raise ScimError(400, "Request body must be a JSON object", "invalidSyntax")
    return data


def _bool(v: Any) -> bool:
    return v if isinstance(v, bool) else str(v).strip().lower() == "true"  # Entra sends "True"/"False"


def _ts(d: datetime) -> str:
    return d.replace(microsecond=0).isoformat().replace("+00:00", "Z") + ("" if d.tzinfo else "Z")


# ----------------------------------------------------------------------------- roles from groups
def _sync_role(db: Session, user: User) -> None:
    """With SCIM_ADMIN_GROUPS / SCIM_MANAGER_GROUPS set, group membership decides the role of SCIM users."""
    if not (settings.scim_admin_groups or settings.scim_manager_groups) or not user.scim_managed:
        return
    names = {g.display_name for g in db.exec(select(ScimGroup).join(ScimGroupMember, ScimGroupMember.group_id == ScimGroup.id)
                                             .where(ScimGroupMember.user_id == user.id)).all()}
    role = Role.ADMIN if names & set(settings.scim_admin_groups) else \
        Role.MANAGER if names & set(settings.scim_manager_groups) else Role.LEARNER
    if role != user.role:
        audit.emit(db, "ROLE_SYNCED", actor="scim", target=user.id, detail=f"{user.role}->{role} via SCIM groups", commit=False)
        user.role = role
        db.add(user)


# ----------------------------------------------------------------------------- users
def user_resource(db: Session, u: User, base: str) -> dict[str, Any]:
    first, _, last = u.name.partition(" ")
    groups = db.exec(select(ScimGroup).join(ScimGroupMember, ScimGroupMember.group_id == ScimGroup.id)
                     .where(ScimGroupMember.user_id == u.id)).all()
    return {
        "schemas": [USER_SCHEMA, ENTERPRISE], "id": u.id, "externalId": u.external_id, "userName": u.email,
        "name": {"formatted": u.name, "givenName": first, "familyName": last}, "displayName": u.name,
        "emails": [{"value": u.email, "type": "work", "primary": True}], "active": u.active,
        "preferredLanguage": u.preferred_language,
        "groups": [{"value": g.id, "display": g.display_name, "$ref": f"{base}/Groups/{g.id}"} for g in groups],
        ENTERPRISE: {"department": u.team},
        "meta": {"resourceType": "User", "created": _ts(u.created_at), "lastModified": _ts(u.created_at),
                 "location": f"{base}/Users/{u.id}"},
    }


def _get_user(db: Session, uid: str) -> User:
    u = db.get(User, uid)
    if not u or u.deleted:
        raise ScimError(404, f"User {uid} not found")
    return u


def _email_from(data: dict[str, Any]) -> str:
    emails = data.get("emails") or []
    primary = next((e for e in emails if isinstance(e, dict) and e.get("primary")), None) or (emails[0] if emails else None)
    user_name = str(data.get("userName") or "").strip().lower()
    return user_name if "@" in user_name else str((primary or {}).get("value") or user_name).strip().lower()


def _name_from(data: dict[str, Any], fallback: str) -> str:
    n = data.get("name") or {}
    full = n.get("formatted") or " ".join(x for x in (n.get("givenName"), n.get("familyName")) if x)
    return str(data.get("displayName") or full or fallback).strip()[:100]


def _apply_user(u: User, data: dict[str, Any]) -> None:
    """Full replace semantics for POST/PUT (attributes absent from the body keep sensible defaults)."""
    email = _email_from(data)
    if not email or "@" not in email:
        raise ScimError(400, "userName (or a primary email) must be an email address", "invalidValue")
    u.email, u.name = email, _name_from(data, email.split("@")[0])
    u.external_id = data.get("externalId") or u.external_id
    if "active" in data:
        u.active = _bool(data["active"])
    dept = (data.get(ENTERPRISE) or {}).get("department")
    u.team = str(dept).strip()[:60] if dept else (u.team or settings.scim_default_team)
    if data.get("preferredLanguage") in LANGUAGES:
        u.preferred_language = data["preferredLanguage"]
    u.scim_managed = True


def _email_taken(db: Session, email: str, except_id: Optional[str] = None) -> Optional[User]:
    other = db.exec(select(User).where(User.email == email)).first()
    return other if other and other.id != except_id else None


@router.post("/Users")
async def create_user(request: Request, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    data = await _body(request)
    email = _email_from(data)
    existing = _email_taken(db, email) if email else None
    if existing and not existing.deleted:
        raise ScimError(409, f"A user with userName {email} already exists", "uniqueness")
    u = existing or User(email=email, name="", password_hash="", role=Role.LEARNER)
    u.deleted, u.active = False, True
    _apply_user(u, data)
    db.add(u)
    db.flush()
    _sync_role(db, u)
    audit.emit(db, "SCIM_USER_CREATED" if not existing else "SCIM_USER_RESTORED", actor=f"scim:{tok.name}", target=u.id, commit=False)
    db.commit()
    base = _base(request)
    return _json(user_resource(db, u, base), 201, f"{base}/Users/{u.id}")


_FILTER = re.compile(r'^\s*([\w.:\[\]]+)\s+eq\s+"((?:[^"\\]|\\.)*)"\s*$', re.I)


def _parse_filter(f: Optional[str]) -> Optional[tuple[str, str]]:
    if not f:
        return None
    m = _FILTER.match(f)
    if not m:
        raise ScimError(400, "Only filters of the form `attribute eq \"value\"` are supported", "invalidFilter")
    return m.group(1).lower(), m.group(2).replace('\\"', '"')


def _page(request: Request, items: list[Any], start: int, count: Optional[int], render) -> JSONResponse:
    start = max(1, start)
    count = MAX_COUNT if count is None else max(0, min(count, MAX_COUNT))
    page = items[start - 1:start - 1 + count]
    return _json({"schemas": [LIST], "totalResults": len(items), "startIndex": start, "itemsPerPage": len(page),
                  "Resources": [render(x) for x in page]})


@router.get("/Users")
def list_users(request: Request, filter: Optional[str] = None, startIndex: int = 1, count: Optional[int] = None,
               tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    q = select(User).where(User.deleted == False).order_by(User.created_at)  # noqa: E712
    f = _parse_filter(filter)
    if f:
        attr, val = f
        if attr in ("username", "emails.value", "emails[type eq \"work\"].value"):
            q = q.where(User.email == val.lower())
        elif attr == "externalid":
            q = q.where(User.external_id == val)
        elif attr == "id":
            q = q.where(User.id == val)
        else:
            raise ScimError(400, f"Filtering on {attr} is not supported", "invalidFilter")
    base = _base(request)
    return _page(request, list(db.exec(q).all()), startIndex, count, lambda u: user_resource(db, u, base))


@router.get("/Users/{uid}")
def get_user(uid: str, request: Request, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    return _json(user_resource(db, _get_user(db, uid), _base(request)))


@router.put("/Users/{uid}")
async def replace_user(uid: str, request: Request, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    u = _get_user(db, uid)
    data = await _body(request)
    if _email_taken(db, _email_from(data), u.id):
        raise ScimError(409, "userName is already used by another user", "uniqueness")
    was_active = u.active
    _apply_user(u, data)
    db.add(u)
    _sync_role(db, u)
    audit.emit(db, _active_event(was_active, u.active) or "SCIM_USER_UPDATED", actor=f"scim:{tok.name}", target=u.id, commit=False)
    db.commit()
    return _json(user_resource(db, u, _base(request)))


def _active_event(before: bool, after: bool) -> Optional[str]:
    return None if before == after else ("SCIM_USER_REACTIVATED" if after else "SCIM_USER_DEACTIVATED")


def _patch_user_attr(u: User, path: str, value: Any, op: str) -> None:
    p = path.lower()
    if op == "remove":
        if p == "externalid":
            u.external_id = None
        elif p in (f"{ENTERPRISE.lower()}:department", "department"):
            u.team = settings.scim_default_team
        return
    if p == "active":
        u.active = _bool(value)
    elif p == "username" or p.startswith("emails"):
        v = value[0].get("value") if isinstance(value, list) and value and isinstance(value[0], dict) else value
        if isinstance(v, str) and "@" in v:
            u.email = v.strip().lower()
    elif p in ("displayname", "name.formatted"):
        u.name = str(value).strip()[:100] or u.name
    elif p == "name.givenname":
        u.name = f"{value} {u.name.partition(' ')[2]}".strip()[:100]
    elif p == "name.familyname":
        u.name = f"{u.name.partition(' ')[0]} {value}".strip()[:100]
    elif p == "name" and isinstance(value, dict):
        u.name = _name_from({"name": value}, u.name)
    elif p == "externalid":
        u.external_id = str(value)
    elif p in (f"{ENTERPRISE.lower()}:department", "department"):
        u.team = str(value).strip()[:60] or u.team
    elif p == ENTERPRISE.lower() and isinstance(value, dict) and value.get("department"):
        u.team = str(value["department"]).strip()[:60]
    # other attributes (title, phoneNumbers, ...) are accepted and ignored


@router.patch("/Users/{uid}")
async def patch_user(uid: str, request: Request, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    u = _get_user(db, uid)
    data = await _body(request)
    ops = data.get("Operations")
    if not isinstance(ops, list):
        raise ScimError(400, "PatchOp requires Operations", "invalidSyntax")
    was_active, email_before = u.active, u.email
    for o in ops:
        op = str(o.get("op", "")).lower()
        if op not in ("add", "replace", "remove"):
            raise ScimError(400, f"Unsupported op {o.get('op')}", "invalidSyntax")
        path, value = o.get("path"), o.get("value")
        if path:
            _patch_user_attr(u, path, value, op)
        elif isinstance(value, dict):  # Okta / Entra: {"op": "replace", "value": {"active": false, "name.givenName": ...}}
            for k, v in value.items():
                _patch_user_attr(u, k, v, op)
        else:
            raise ScimError(400, "PATCH operation needs a path or an object value", "invalidSyntax")
    if u.email != email_before and _email_taken(db, u.email, u.id):
        raise ScimError(409, "userName is already used by another user", "uniqueness")
    u.scim_managed = True
    db.add(u)
    _sync_role(db, u)
    audit.emit(db, _active_event(was_active, u.active) or "SCIM_USER_UPDATED", actor=f"scim:{tok.name}", target=u.id, commit=False)
    db.commit()
    return _json(user_resource(db, u, _base(request)))


@router.delete("/Users/{uid}")
def delete_user(uid: str, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    u = _get_user(db, uid)
    u.deleted, u.active = True, False
    for m in db.exec(select(ScimGroupMember).where(ScimGroupMember.user_id == u.id)).all():
        db.delete(m)
    db.add(u)
    audit.emit(db, "SCIM_USER_DELETED", actor=f"scim:{tok.name}", target=u.id, commit=False)
    db.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------------------- groups
def group_resource(db: Session, g: ScimGroup, base: str, with_members: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schemas": [GROUP_SCHEMA], "id": g.id, "externalId": g.external_id, "displayName": g.display_name,
        "meta": {"resourceType": "Group", "created": _ts(g.created_at), "lastModified": _ts(g.updated_at),
                 "location": f"{base}/Groups/{g.id}"},
    }
    if with_members:
        users = db.exec(select(User).join(ScimGroupMember, ScimGroupMember.user_id == User.id)
                        .where(ScimGroupMember.group_id == g.id)).all()
        out["members"] = [{"value": u.id, "display": u.name, "$ref": f"{base}/Users/{u.id}"} for u in users]
    return out


def _get_group(db: Session, gid: str) -> ScimGroup:
    g = db.get(ScimGroup, gid)
    if not g:
        raise ScimError(404, f"Group {gid} not found")
    return g


def _member_ids(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value] if value else []
    return [str(i.get("value")) for i in items if isinstance(i, dict) and i.get("value")]


def _set_members(db: Session, g: ScimGroup, add: list[str] = (), remove: list[str] = (), replace: Optional[list[str]] = None) -> set[str]:
    """Change membership; returns the ids of users whose role may need recalculating."""
    current = {m.user_id: m for m in db.exec(select(ScimGroupMember).where(ScimGroupMember.group_id == g.id)).all()}
    if replace is not None:
        remove, add = [u for u in current if u not in replace], replace
    touched: set[str] = set()
    for uid in remove:
        if uid in current:
            db.delete(current.pop(uid))
            touched.add(uid)
    for uid in add:
        u = db.get(User, uid)
        if not u or u.deleted:
            raise ScimError(400, f"Member {uid} is not a known user", "invalidValue")
        if uid not in current:
            db.add(ScimGroupMember(group_id=g.id, user_id=uid))
            current[uid] = None
            touched.add(uid)
    g.updated_at = utcnow()
    db.add(g)
    db.flush()
    return touched


def _resync(db: Session, user_ids: set[str]) -> None:
    for uid in user_ids:
        u = db.get(User, uid)
        if u:
            _sync_role(db, u)


@router.post("/Groups")
async def create_group(request: Request, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    data = await _body(request)
    name = str(data.get("displayName") or "").strip()
    if not name:
        raise ScimError(400, "displayName is required", "invalidValue")
    if db.exec(select(ScimGroup).where(ScimGroup.display_name == name)).first():
        raise ScimError(409, f"Group {name} already exists", "uniqueness")
    g = ScimGroup(display_name=name[:200], external_id=data.get("externalId"))
    db.add(g)
    db.flush()
    _resync(db, _set_members(db, g, add=_member_ids(data.get("members"))))
    audit.emit(db, "SCIM_GROUP_CREATED", actor=f"scim:{tok.name}", target=g.id, detail=name, commit=False)
    db.commit()
    base = _base(request)
    return _json(group_resource(db, g, base), 201, f"{base}/Groups/{g.id}")


@router.get("/Groups")
def list_groups(request: Request, filter: Optional[str] = None, startIndex: int = 1, count: Optional[int] = None,
                excludedAttributes: Optional[str] = None, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    q = select(ScimGroup).order_by(ScimGroup.created_at)
    f = _parse_filter(filter)
    if f:
        attr, val = f
        col = {"displayname": ScimGroup.display_name, "externalid": ScimGroup.external_id, "id": ScimGroup.id}.get(attr)
        if col is None:
            raise ScimError(400, f"Filtering on {attr} is not supported", "invalidFilter")
        q = q.where(col == val)
    members = "members" not in (excludedAttributes or "").lower()
    base = _base(request)
    return _page(request, list(db.exec(q).all()), startIndex, count, lambda g: group_resource(db, g, base, members))


@router.get("/Groups/{gid}")
def get_group(gid: str, request: Request, excludedAttributes: Optional[str] = None,
              tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    return _json(group_resource(db, _get_group(db, gid), _base(request), "members" not in (excludedAttributes or "").lower()))


@router.put("/Groups/{gid}")
async def replace_group(gid: str, request: Request, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    g = _get_group(db, gid)
    data = await _body(request)
    g.display_name = str(data.get("displayName") or g.display_name).strip()[:200]
    g.external_id = data.get("externalId") or g.external_id
    touched = _set_members(db, g, replace=_member_ids(data.get("members")))
    _resync(db, touched | {m.user_id for m in db.exec(select(ScimGroupMember).where(ScimGroupMember.group_id == g.id)).all()})
    audit.emit(db, "SCIM_GROUP_UPDATED", actor=f"scim:{tok.name}", target=g.id, commit=False)
    db.commit()
    return _json(group_resource(db, g, _base(request)))


_MEMBER_FILTER = re.compile(r'^members\[value eq "([^"]+)"\]$', re.I)


@router.patch("/Groups/{gid}")
async def patch_group(gid: str, request: Request, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    g = _get_group(db, gid)
    data = await _body(request)
    ops = data.get("Operations")
    if not isinstance(ops, list):
        raise ScimError(400, "PatchOp requires Operations", "invalidSyntax")
    touched: set[str] = set()
    renamed = False
    for o in ops:
        op, path, value = str(o.get("op", "")).lower(), str(o.get("path") or ""), o.get("value")
        m = _MEMBER_FILTER.match(path)
        if path.lower() == "members":
            if op == "add":
                touched |= _set_members(db, g, add=_member_ids(value))
            elif op == "remove":
                touched |= _set_members(db, g, remove=_member_ids(value)) if value else _set_members(db, g, replace=[])
            elif op == "replace":
                touched |= _set_members(db, g, replace=_member_ids(value))
        elif m and op == "remove":
            touched |= _set_members(db, g, remove=[m.group(1)])
        elif path.lower() == "displayname" or (not path and isinstance(value, dict)):
            new = value.get("displayName") if isinstance(value, dict) else value
            if new:
                g.display_name, renamed = str(new).strip()[:200], True
            if isinstance(value, dict) and "members" in value:
                touched |= _set_members(db, g, replace=_member_ids(value["members"]))
        elif path.lower() == "externalid":
            g.external_id = None if op == "remove" else str(value)
        elif op not in ("add", "replace", "remove"):
            raise ScimError(400, f"Unsupported op {o.get('op')}", "invalidSyntax")
    if renamed:  # a rename can move everyone in or out of a role-granting group
        touched |= {m.user_id for m in db.exec(select(ScimGroupMember).where(ScimGroupMember.group_id == g.id)).all()}
    g.updated_at = utcnow()
    db.add(g)
    _resync(db, touched)
    audit.emit(db, "SCIM_GROUP_UPDATED", actor=f"scim:{tok.name}", target=g.id, detail=f"members changed={len(touched)}", commit=False)
    db.commit()
    return Response(status_code=204)


@router.delete("/Groups/{gid}")
def delete_group(gid: str, tok: ScimToken = Depends(scim_auth), db: Session = Depends(get_db)):
    g = _get_group(db, gid)
    touched = _set_members(db, g, replace=[])
    db.delete(g)
    db.flush()
    _resync(db, touched)
    audit.emit(db, "SCIM_GROUP_DELETED", actor=f"scim:{tok.name}", target=gid, detail=g.display_name, commit=False)
    db.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------------------- discovery
@router.get("/ServiceProviderConfig")
def service_provider_config(request: Request):
    return _json({
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "documentationUri": "https://github.com/mrachariyaai/aalai-roleplay#scim-provisioning",
        "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": MAX_COUNT}, "changePassword": {"supported": False},
        "sort": {"supported": False}, "etag": {"supported": False},
        "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer token",
                                   "description": "Token created by an aalai admin", "primary": True}],
        "meta": {"resourceType": "ServiceProviderConfig", "location": f"{_base(request)}/ServiceProviderConfig"},
    })


@router.get("/ResourceTypes")
def resource_types(request: Request):
    base = _base(request)
    items = [{"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "User", "name": "User",
              "endpoint": "/Users", "schema": USER_SCHEMA, "schemaExtensions": [{"schema": ENTERPRISE, "required": False}],
              "meta": {"resourceType": "ResourceType", "location": f"{base}/ResourceTypes/User"}},
             {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "Group", "name": "Group",
              "endpoint": "/Groups", "schema": GROUP_SCHEMA,
              "meta": {"resourceType": "ResourceType", "location": f"{base}/ResourceTypes/Group"}}]
    return _json({"schemas": [LIST], "totalResults": 2, "startIndex": 1, "itemsPerPage": 2, "Resources": items})


@router.get("/Schemas")
def schemas():
    def attr(name, typ="string", multi=False, required=False, sub=None):
        a = {"name": name, "type": typ, "multiValued": multi, "required": required, "mutability": "readWrite",
             "returned": "default", "uniqueness": "server" if name == "userName" else "none"}
        if sub:
            a["subAttributes"] = sub
        return a
    user = {"id": USER_SCHEMA, "name": "User", "attributes": [
        attr("userName", required=True), attr("externalId"), attr("displayName"), attr("active", "boolean"),
        attr("preferredLanguage"),
        attr("name", "complex", sub=[attr("formatted"), attr("givenName"), attr("familyName")]),
        attr("emails", "complex", multi=True, sub=[attr("value"), attr("type"), attr("primary", "boolean")])]}
    group = {"id": GROUP_SCHEMA, "name": "Group", "attributes": [
        attr("displayName", required=True), attr("externalId"),
        attr("members", "complex", multi=True, sub=[attr("value"), attr("display")])]}
    ent = {"id": ENTERPRISE, "name": "EnterpriseUser", "attributes": [attr("department")]}
    res = [{**s, "schemas": ["urn:ietf:params:scim:schemas:core:2.0:Schema"]} for s in (user, group, ent)]
    return _json({"schemas": [LIST], "totalResults": 3, "startIndex": 1, "itemsPerPage": 3, "Resources": res})

"""Admin: identity & provisioning setup — SSO/SAML endpoints to give the identity provider, and SCIM tokens."""
from __future__ import annotations

import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select

from .. import audit
from ..config import settings
from ..db import get_db
from ..models import Role, ScimGroup, ScimGroupMember, ScimToken, User
from ..responses import ok
from ..security import require_role
from ..services import oidc, saml

router = APIRouter(prefix="/api/v1/admin/identity", tags=["identity"])
admin_only = require_role(Role.ADMIN)


def _base(request: Request) -> str:
    return settings.public_base_url or str(request.base_url).rstrip("/")


def token_out(t: ScimToken) -> dict:
    return {"id": t.id, "name": t.name, "prefix": t.prefix, "created_by": t.created_by,
            "created_at": t.created_at.isoformat(), "revoked": t.revoked,
            "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None}


@router.get("")
def overview(request: Request, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Everything an admin needs to paste into Okta / Entra ID / Google Workspace."""
    base = _base(request)
    groups = db.exec(select(ScimGroup.display_name, func.count(ScimGroupMember.user_id))
                     .join(ScimGroupMember, ScimGroupMember.group_id == ScimGroup.id, isouter=True)
                     .group_by(ScimGroup.id).order_by(ScimGroup.display_name)).all()
    return ok({
        "password_login": settings.password_login,
        "oidc": [{"id": p.id, "label": p.label, "issuer": p.issuer,
                  "redirect_uri": f"{base}/api/v1/auth/sso/{p.id}/callback"} for p in oidc.load_providers().values()],
        "saml": [{"id": p.id, "label": p.label,
                  "entity_id": f"{base}/api/v1/auth/saml/{p.id}/metadata",
                  "metadata_url": f"{base}/api/v1/auth/saml/{p.id}/metadata",
                  "acs_url": f"{base}/api/v1/auth/saml/{p.id}/acs",
                  "idp_initiated": p.allow_idp_initiated} for p in saml.load_providers().values()],
        "scim": {
            "base_url": f"{base}/scim/v2",
            "tokens": [token_out(t) for t in db.exec(select(ScimToken).order_by(ScimToken.created_at.desc())).all()],
            "admin_groups": list(settings.scim_admin_groups), "manager_groups": list(settings.scim_manager_groups),
            "default_team": settings.scim_default_team,
            "users": db.exec(select(func.count()).select_from(User)
                             .where(User.scim_managed == True, User.deleted == False)).one(),  # noqa: E712
            "groups": [{"name": n, "members": c} for n, c in groups],
        },
    })


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


@router.post("/scim-tokens")
def create_token(body: TokenIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Create a SCIM bearer token. The secret is returned once and only its hash is stored."""
    secret = "scim_" + secrets.token_urlsafe(32)
    t = ScimToken(name=body.name.strip(), token_hash=hashlib.sha256(secret.encode()).hexdigest(),
                  prefix=secret[:9], created_by=admin.id)
    db.add(t)
    db.commit()
    ref = audit.emit(db, "SCIM_TOKEN_CREATED", actor=admin.id, target=t.id, detail=t.name)
    return ok({**token_out(t), "token": secret}, audit_ref=ref)


@router.delete("/scim-tokens/{tid}")
def revoke_token(tid: str, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    t = db.get(ScimToken, tid)
    if not t:
        raise HTTPException(404, "Token not found")
    t.revoked = True
    db.add(t)
    db.commit()
    ref = audit.emit(db, "SCIM_TOKEN_REVOKED", actor=admin.id, target=t.id, detail=t.name)
    return ok(token_out(t), audit_ref=ref)

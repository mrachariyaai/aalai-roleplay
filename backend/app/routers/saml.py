"""SAML 2.0 sign-in: SP metadata, SP-initiated start, and the assertion consumer service (ACS)."""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlmodel import Session, select

from .. import audit
from ..config import settings
from ..db import get_db
from ..models import SamlReplay, SamlRequest, utcnow
from ..services import identity, saml
from .sso import _base, _fail, _safe_next, signed_in

router = APIRouter(prefix="/api/v1/auth/saml", tags=["saml"])
REQUEST_TTL = timedelta(minutes=10)
COOKIE = "aalai_saml"


def _provider(pid: str) -> saml.SamlProvider:
    p = saml.load_providers().get(pid)
    if not p:
        raise HTTPException(404, "Unknown SAML provider")
    return p


def sp_entity_id(request: Request, pid: str) -> str:
    return f"{_base(request)}/api/v1/auth/saml/{pid}/metadata"


def acs_url(request: Request, pid: str) -> str:
    return f"{_base(request)}/api/v1/auth/saml/{pid}/acs"


@router.get("/{pid}/metadata")
def metadata(pid: str, request: Request):
    """SP metadata to upload to the identity provider (entity id + ACS URL)."""
    _provider(pid)
    return Response(saml.sp_metadata(sp_entity_id(request, pid), acs_url(request, pid)), media_type="application/samlmetadata+xml")


@router.get("/{pid}/start")
async def start(pid: str, request: Request, next: Optional[str] = None, popup: bool = False,
                db: Session = Depends(get_db)):
    p = _provider(pid)
    try:
        idp = await saml.idp_for(p)
    except identity.SignInError as e:
        return _fail(request, e.code, e.message, popup)
    rid = saml.new_request_id()
    db.add(SamlRequest(id=rid, provider=pid, next_path=_safe_next(next), popup=popup))
    db.commit()
    r = RedirectResponse(saml.authn_request_url(idp, sp_entity_id(request, pid), acs_url(request, pid), rid, rid), 302)
    https = _base(request).startswith("https://")
    # Binds the response to this browser. The IdP POSTs cross-site, so this needs SameSite=None (HTTPS only).
    r.set_cookie(COOKIE, rid, max_age=int(REQUEST_TTL.total_seconds()), path="/api/v1/auth/saml", httponly=True,
                 secure=https, samesite="none" if https else "lax")
    return r


@router.post("/{pid}/acs")
async def acs(pid: str, request: Request, SAMLResponse: str = Form(...), RelayState: Optional[str] = Form(None),
              db: Session = Depends(get_db)):
    p = _provider(pid)
    pending = db.get(SamlRequest, RelayState) if RelayState else None
    if pending and (pending.provider != pid or pending.used
                    or pending.created_at.replace(tzinfo=utcnow().tzinfo) + REQUEST_TTL < utcnow()):
        pending = None
    popup = bool(pending and pending.popup)
    try:
        if pending and _base(request).startswith("https://") and request.cookies.get(COOKIE) != pending.id:
            raise identity.SignInError("session_expired", "Your sign-in started in another browser. Please try again.")
        if RelayState and not pending and not p.allow_idp_initiated:
            raise identity.SignInError("session_expired", "Your sign-in took too long. Please try again.")
        idp = await saml.idp_for(p)
        a = saml.parse_response(SAMLResponse, idp, sp_entity_id(request, pid), acs_url(request, pid),
                                pending.id if pending else None, p.allow_idp_initiated)
        key = f"{pid}:{a.id}"
        if not a.id or db.get(SamlReplay, key):
            raise identity.SignInError("replayed", "This sign-in response was already used. Please sign in again.")
        db.add(SamlReplay(id=key, expires_at=a.not_on_or_after))
        if pending:
            pending.used = True
            db.add(pending)
        db.commit()
        f = saml.profile_fields(p, a)
        user = identity.resolve_user(db, p.policy, identity.Profile(
            provider=p.key, subject=a.subject, email=f["email"], email_verified=p.trust_email,
            name=f["name"], team=f["team"], groups=f["groups"]))
    except identity.SignInError as e:
        audit.emit(db, "SSO_LOGIN", target=p.key, outcome="FAILURE", detail=f"{e.code}: {e.message}")
        r = _fail(request, e.code, e.message, popup, status_code=303)
        r.delete_cookie(COOKIE, path="/api/v1/auth/saml")
        return r
    # Expired replay entries are pruned opportunistically.
    for old in db.exec(select(SamlReplay).where(SamlReplay.expires_at < utcnow() - timedelta(days=1))).all():
        db.delete(old)
    r = signed_in(request, db, user, p.key, pending.next_path if pending else "/", popup, status_code=303)
    r.delete_cookie(COOKIE, path="/api/v1/auth/saml")
    return r

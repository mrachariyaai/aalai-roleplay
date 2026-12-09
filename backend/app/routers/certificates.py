"""Certificates: list, view, download as PDF, revoke, and public verification."""
from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlmodel import Session, select

from .. import audit
from ..db import get_db
from ..models import Certificate, LearningPath, Role, Scenario, User
from ..responses import ok
from ..security import current_user, require_role
from ..services.certificates import cert_out, render_pdf

router = APIRouter(prefix="/api/v1/certificates", tags=["certificates"])
CODE_RE = re.compile(r"^AALAI(-[A-Z0-9]{4}){4}$")


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _can_see(viewer: User, owner: Optional[User]) -> bool:
    if viewer.role == Role.ADMIN:
        return True
    if owner is None:
        return False
    return viewer.id == owner.id or (viewer.role == Role.MANAGER and viewer.team == owner.team)


def _load(db: Session, cert_id: str, viewer: User) -> tuple[Certificate, User, Optional[Scenario]]:
    c = db.get(Certificate, cert_id)
    owner = db.get(User, c.user_id) if c else None
    if not c or not _can_see(viewer, owner):
        raise HTTPException(404, "Certificate not found")
    return c, owner, db.get(Scenario, c.scenario_id)


def _path(db: Session, c: Certificate) -> Optional[LearningPath]:
    return db.get(LearningPath, c.path_id) if c.path_id else None


@router.get("")
def list_certificates(request: Request, scope: str = "mine", user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    """Own certificates, or (managers/admins, scope=team) everyone they manage."""
    q = select(Certificate).order_by(Certificate.updated_at.desc())
    if scope == "team" and user.role in (Role.MANAGER, Role.ADMIN):
        users = {u.id: u for u in db.exec(select(User)).all() if _can_see(user, u)}
        rows = [c for c in db.exec(q).all() if c.user_id in users]
    else:
        users = {user.id: user}
        rows = list(db.exec(q.where(Certificate.user_id == user.id)).all())
    scen = {s.id: s for s in db.exec(select(Scenario)).all()}
    paths = {p.id: p for p in db.exec(select(LearningPath)).all()}
    return ok([cert_out(c, users.get(c.user_id), scen.get(c.scenario_id), _base(request), path=paths.get(c.path_id))
               for c in rows])


@router.get("/verify/{code}")
def verify(code: str, request: Request, db: Session = Depends(get_db)):
    """Public: anyone holding the code can check the certificate is genuine. Shows no internal ids."""
    code = code.strip().upper()
    c = db.exec(select(Certificate).where(Certificate.code == code)).first() if CODE_RE.match(code) else None
    if not c:
        raise HTTPException(404, {"code": "CERTIFICATE_NOT_FOUND", "message": "No certificate with this code."})
    audit.emit(db, "CERTIFICATE_VERIFIED", target=c.id, detail="public verification")
    return ok(cert_out(c, db.get(User, c.user_id), db.get(Scenario, c.scenario_id), _base(request), public=True,
                       path=_path(db, c)))


@router.get("/{cert_id}")
def get_certificate(cert_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c, owner, s = _load(db, cert_id, user)
    return ok(cert_out(c, owner, s, _base(request), path=_path(db, c)))


@router.get("/{cert_id}/pdf")
def certificate_pdf(cert_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c, owner, s = _load(db, cert_id, user)
    pdf = render_pdf(cert_out(c, owner, s, _base(request), path=_path(db, c)))
    audit.emit(db, "CERTIFICATE_DOWNLOADED", actor=user.id, target=c.id)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="certificate-{c.code}.pdf"'})


class RevokeIn(BaseModel):
    reason: str = ""


@router.post("/{cert_id}/revoke")
def revoke(cert_id: str, body: RevokeIn, request: Request,
           user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)), db: Session = Depends(get_db)):
    """Managers (own team) and admins can revoke; verification then shows it as revoked."""
    c, owner, s = _load(db, cert_id, user)
    c.revoked, c.revoked_reason = True, body.reason.strip()[:300]
    db.add(c)
    db.commit()
    ref = audit.emit(db, "CERTIFICATE_REVOKED", actor=user.id, target=c.id, detail=c.revoked_reason)
    return ok(cert_out(c, owner, s, _base(request), path=_path(db, c)), audit_ref=ref)

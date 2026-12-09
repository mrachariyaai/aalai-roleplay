"""Data & privacy: retention policy, purge, legal hold, per-user export (DPDP/GDPR access) and erasure."""
from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlmodel import Session, select

from .. import audit
from ..config import settings
from ..db import get_db
from ..models import CallAnalysis, Role, RoleplaySession, User, utcnow
from ..responses import ok
from ..security import current_user, require_role
from ..services import retention as svc
from ..services.notify import notify

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])
admin_only = require_role(Role.ADMIN)


def _policy_out(db: Session) -> dict[str, Any]:
    return {"policy": svc.get_policy(db), "last_run": svc.last_run(db),
            "scheduler_hours": settings.retention_interval_hours, "min_audit_days": svc.MIN_AUDIT_DAYS}


# ----------------------------------------------------------------------------- everyone
@router.get("/me")
def my_privacy(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What the organisation keeps about the caller, and for how long (transparency notice)."""
    p = svc.get_policy(db)
    n_sessions = db.exec(select(func.count()).select_from(RoleplaySession).where(RoleplaySession.user_id == user.id)).one()
    n_calls = db.exec(select(func.count()).select_from(CallAnalysis).where(CallAnalysis.user_id == user.id)).one()
    return ok({"policy": p, "sessions": n_sessions, "calls": n_calls, "legal_hold": user.legal_hold})


@router.get("/me/export")
def export_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Download everything held about the caller (right of access / portability)."""
    data = svc.export_user(db, user, user)
    audit.emit(db, "DATA_EXPORTED", actor=user.id, target=user.id, detail="self-service")
    return _zip(data, user)


class ErasureRequestIn(BaseModel):
    reason: str = Field("", max_length=1000)


@router.post("/me/erasure-request")
def request_erasure(body: ErasureRequestIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Ask the administrators to erase the caller's data (they confirm and carry it out)."""
    admins = db.exec(select(User).where(User.role == Role.ADMIN, User.active == True, User.deleted == False)).all()  # noqa: E712
    for a in admins:
        notify(db, a.id, "erasure_request", f"{user.name} asked for their data to be erased",
               body.reason.strip()[:300], f"/privacy?user={user.id}")
    db.commit()
    ref = audit.emit(db, "ERASURE_REQUESTED", actor=user.id, target=user.id, detail=body.reason.strip()[:500])
    return ok({"requested": True, "admins_notified": len(admins)}, audit_ref=ref)


# ----------------------------------------------------------------------------- admin: policy
@router.get("/policy")
def get_policy(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    return ok(_policy_out(db))


class PolicyIn(BaseModel):
    storage_mode: str = "full"
    transcript_days: int = 0
    call_days: int = 0
    session_delete_days: int = 0
    notification_days: int = 0
    audit_days: int = 0


@router.put("/policy")
def put_policy(body: PolicyIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    before = svc.get_policy(db)
    try:
        p = svc.set_policy(db, body.model_dump(), user.id)
    except ValueError as e:
        raise HTTPException(400, {"code": "INVALID_POLICY", "message": str(e)})
    changed = {k: [before[k], p[k]] for k in p if before.get(k) != p[k]}
    ref = audit.emit(db, "RETENTION_POLICY_CHANGED", actor=user.id, detail=json.dumps(changed))
    return ok(_policy_out(db), audit_ref=ref)


@router.post("/purge")
def purge(dry_run: bool = True, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Preview (dry_run=true, default) or apply the retention policy now."""
    return ok(svc.run_purge(db, dry_run=dry_run, actor=user.id))


# ----------------------------------------------------------------------------- admin: people
@router.get("/users")
def users(q: str = "", user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """People with how much is held about each (erased accounts are listed separately)."""
    query = select(User)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where((func.lower(User.name).like(like)) | (func.lower(User.email).like(like)))
    people = db.exec(query.order_by(User.name)).all()
    sc = dict(db.exec(select(RoleplaySession.user_id, func.count()).group_by(RoleplaySession.user_id)).all())
    cc = dict(db.exec(select(CallAnalysis.user_id, func.count()).group_by(CallAnalysis.user_id)).all())
    rows = [{"id": u.id, "name": u.name, "email": u.email, "role": u.role, "team": u.team, "active": u.active,
             "legal_hold": u.legal_hold, "erased_at": u.erased_at.isoformat() if u.erased_at else None,
             "sessions": sc.get(u.id, 0), "calls": cc.get(u.id, 0)}
            for u in people if not (u.deleted and not u.erased_at)]
    return ok(rows)


def _zip(data: bytes, u: User) -> Response:
    slug = re.sub(r"[^a-z0-9]+", "-", u.name.lower()).strip("-") or "user"
    fname = f"aalai-data-{slug}-{utcnow().strftime('%Y%m%d')}.zip"
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


def _user(db: Session, user_id: str) -> User:
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "User not found"})
    return u


@router.get("/users/{user_id}/export")
def export_user(user_id: str, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = _user(db, user_id)
    data = svc.export_user(db, u, user)
    audit.emit(db, "DATA_EXPORTED", actor=user.id, target=u.id, detail="by administrator")
    return _zip(data, u)


class EraseIn(BaseModel):
    confirm_email: str


@router.post("/users/{user_id}/erase")
def erase(user_id: str, body: EraseIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Delete the person's sessions, calls, certificates and records and anonymise the account. Irreversible."""
    u = _user(db, user_id)
    if u.erased_at:
        raise HTTPException(409, {"code": "ALREADY_ERASED", "message": "This account was already erased"})
    if body.confirm_email.strip().lower() != u.email.lower():
        raise HTTPException(400, {"code": "CONFIRMATION_MISMATCH", "message": "Type the person's e-mail address to confirm"})
    try:
        counts = svc.erase_user(db, u, user)
    except svc.ErasureBlocked as e:
        raise HTTPException(409, {"code": "ERASURE_BLOCKED", "message": str(e)})
    ref = audit.emit(db, "USER_ERASED", actor=user.id, target=u.id, detail=json.dumps(counts))  # ids only
    return ok({"erased": u.id, "counts": counts}, audit_ref=ref)


class HoldIn(BaseModel):
    hold: bool
    reason: str = Field("", max_length=500)


def _hold_reason(body: HoldIn) -> str:
    if body.hold and not body.reason.strip():
        raise HTTPException(400, {"code": "REASON_REQUIRED", "message": "Give a reason (e.g. the matter or ticket number)"})
    return body.reason.strip()


@router.put("/users/{user_id}/hold")
def hold_user(user_id: str, body: HoldIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    reason = _hold_reason(body)
    u = _user(db, user_id)
    u.legal_hold = body.hold
    db.add(u)
    db.commit()
    ref = audit.emit(db, "LEGAL_HOLD_SET" if body.hold else "LEGAL_HOLD_LIFTED", actor=user.id, target=u.id, detail=reason)
    return ok({"id": u.id, "legal_hold": u.legal_hold}, audit_ref=ref)


@router.put("/sessions/{session_id}/hold")
def hold_session(session_id: str, body: HoldIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    reason = _hold_reason(body)
    rs = db.get(RoleplaySession, session_id)
    if not rs:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "Session not found"})
    rs.legal_hold = body.hold
    db.add(rs)
    db.commit()
    ref = audit.emit(db, "LEGAL_HOLD_SET" if body.hold else "LEGAL_HOLD_LIFTED", actor=user.id, target=rs.user_id,
                     session_id=rs.id, detail=reason)
    return ok({"id": rs.id, "legal_hold": rs.legal_hold}, audit_ref=ref)


@router.put("/calls/{call_id}/hold")
def hold_call(call_id: str, body: HoldIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    reason = _hold_reason(body)
    c = db.get(CallAnalysis, call_id)
    if not c:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "Call not found"})
    c.legal_hold = body.hold
    db.add(c)
    db.commit()
    ref = audit.emit(db, "LEGAL_HOLD_SET" if body.hold else "LEGAL_HOLD_LIFTED", actor=user.id, target=c.id, detail=reason)
    return ok({"id": c.id, "legal_hold": c.legal_hold}, audit_ref=ref)


@router.get("/holds")
def holds(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Everything currently on legal hold."""
    people = db.exec(select(User).where(User.legal_hold == True)).all()  # noqa: E712
    sess = db.exec(select(RoleplaySession, User).join(User, User.id == RoleplaySession.user_id)
                   .where(RoleplaySession.legal_hold == True)).all()  # noqa: E712
    calls = db.exec(select(CallAnalysis, User).join(User, User.id == CallAnalysis.user_id)
                    .where(CallAnalysis.legal_hold == True)).all()  # noqa: E712
    return ok({"users": [{"id": u.id, "name": u.name, "email": u.email} for u in people],
               "sessions": [{"id": rs.id, "learner": u.name, "started_at": rs.started_at.isoformat()} for rs, u in sess],
               "calls": [{"id": c.id, "title": c.title, "learner": u.name} for c, u in calls]})

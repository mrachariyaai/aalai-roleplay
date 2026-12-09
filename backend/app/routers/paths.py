"""Learning paths: build (managers), enrol / assign, and track progress."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import audit
from ..config import settings
from ..db import get_db
from ..models import LearningPath, PathEnrollment, PathStep, Role, Scenario, User
from ..responses import ok
from ..security import current_user, require_role
from ..services import paths as svc
from ..services import xapi
from ..services.notify import notify

router = APIRouter(prefix="/api/v1/paths", tags=["paths"])
manager = require_role(Role.MANAGER, Role.ADMIN)


class StepIn(BaseModel):
    scenario_id: str
    min_score: Optional[int] = Field(default=None, ge=0, le=100)


class PathIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    team: Optional[str] = None
    pass_mark: int = Field(default=70, ge=0, le=100)
    is_published: bool = True
    steps: list[StepIn] = Field(min_length=1, max_length=30)


class AssignIn(BaseModel):
    learner_ids: list[str] = Field(min_length=1)
    due_date: Optional[datetime] = None


def _load(db: Session, path_id: str, user: User) -> LearningPath:
    p = db.get(LearningPath, path_id)
    if not p or not svc.visible_to(p, user):
        raise HTTPException(404, "Learning path not found")
    return p


def _can_edit(p: LearningPath, user: User) -> bool:
    return user.role == Role.ADMIN or (user.role == Role.MANAGER and (p.created_by == user.id or p.team == user.team))


def path_out(db: Session, p: LearningPath, user: User, steps: Optional[list[PathStep]] = None) -> dict[str, Any]:
    steps = steps if steps is not None else svc.steps_of(db, p.id)
    enr = db.exec(select(PathEnrollment).where(PathEnrollment.path_id == p.id, PathEnrollment.user_id == user.id)).first()
    prog = svc.progress(db, p, user.id, steps)
    minutes = sum(s["duration_minutes"] or 0 for s in prog["steps"])
    return {"id": p.id, "title": p.title, "description": p.description, "team": p.team, "pass_mark": p.pass_mark,
            "is_published": p.is_published, "created_by": p.created_by, "step_count": len(steps), "minutes": minutes,
            "can_edit": _can_edit(p, user), "progress": prog,
            "enrollment": {"status": enr.status, "due_date": enr.due_date.isoformat() if enr.due_date else None,
                           "started_at": enr.started_at.isoformat(),
                           "completed_at": enr.completed_at.isoformat() if enr.completed_at else None} if enr else None}


def _validate(db: Session, body: PathIn, user: User) -> None:
    ids = [s.scenario_id for s in body.steps]
    if len(set(ids)) != len(ids):
        raise HTTPException(400, "A scenario can appear only once in a path")
    found = {s.id: s for s in db.exec(select(Scenario).where(Scenario.id.in_(ids))).all()}
    for sid in ids:
        s = found.get(sid)
        if not s or s.private_to:
            raise HTTPException(400, f"Unknown scenario {sid}")
    if user.role == Role.MANAGER and body.team not in (None, user.team):
        raise HTTPException(403, "Managers can create paths for their own team or for everyone")


def _write_steps(db: Session, p: LearningPath, body: PathIn) -> list[PathStep]:
    for old in svc.steps_of(db, p.id):
        db.delete(old)
    db.flush()
    steps = [PathStep(path_id=p.id, position=i, scenario_id=s.scenario_id, min_score=s.min_score) for i, s in enumerate(body.steps)]
    db.add_all(steps)
    return steps


@router.get("")
def list_paths(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = [p for p in db.exec(select(LearningPath).order_by(LearningPath.created_at)).all() if svc.visible_to(p, user)]
    return ok([path_out(db, p, user) for p in rows])


@router.get("/{path_id}")
def get_path(path_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return ok(path_out(db, _load(db, path_id, user), user))


@router.post("")
def create_path(body: PathIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    _validate(db, body, user)
    p = LearningPath(title=body.title.strip(), description=body.description.strip(), team=body.team or None,
                     pass_mark=body.pass_mark, is_published=body.is_published, created_by=user.id)
    db.add(p)
    db.flush()
    steps = _write_steps(db, p, body)
    db.commit()
    ref = audit.emit(db, "PATH_CREATED", actor=user.id, target=p.id, detail=f"{p.title} ({len(steps)} steps)")
    return ok(path_out(db, p, user, steps), audit_ref=ref)


@router.put("/{path_id}")
def update_path(path_id: str, body: PathIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    p = _load(db, path_id, user)
    if not _can_edit(p, user):
        raise HTTPException(403, "Not permitted to edit this path")
    _validate(db, body, user)
    p.title, p.description, p.team = body.title.strip(), body.description.strip(), body.team or None
    p.pass_mark, p.is_published = body.pass_mark, body.is_published
    db.add(p)
    steps = _write_steps(db, p, body)
    db.commit()
    ref = audit.emit(db, "PATH_UPDATED", actor=user.id, target=p.id)
    return ok(path_out(db, p, user, steps), audit_ref=ref)


@router.delete("/{path_id}")
def archive_path(path_id: str, user: User = Depends(manager), db: Session = Depends(get_db)):
    """Unpublish (enrollments and certificates are kept)."""
    p = _load(db, path_id, user)
    if not _can_edit(p, user):
        raise HTTPException(403, "Not permitted to edit this path")
    p.is_published = False
    db.add(p)
    db.commit()
    return ok({"id": p.id, "is_published": False}, audit_ref=audit.emit(db, "PATH_ARCHIVED", actor=user.id, target=p.id))


def _enroll(db: Session, p: LearningPath, learner: User, by: Optional[str], due: Optional[datetime]) -> tuple[PathEnrollment, dict]:
    enr = db.exec(select(PathEnrollment).where(PathEnrollment.path_id == p.id, PathEnrollment.user_id == learner.id)).first()
    if enr is None:
        enr = PathEnrollment(path_id=p.id, user_id=learner.id, assigned_by=by, due_date=due)
        db.add(enr)
        db.flush()
    elif due:
        enr.due_date = due
    update = svc.sync_enrollment(db, enr, notify_user=False)  # prior practice counts straight away
    return enr, update


def _push_path_xapi(request: Request, update: dict, learner: User, p: LearningPath) -> None:
    if settings.lrs_enabled and update.get("event") == "completed":
        from .sessions import _push_xapi
        _push_xapi(xapi.path_statements(p, learner, update.get("_cert"), update.get("average_score"),
                                        settings.public_base_url or str(request.base_url)), p.id)


@router.post("/{path_id}/enroll")
def enroll(path_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _load(db, path_id, user)
    if not p.is_published:
        raise HTTPException(409, "This path is not published")
    enr, update = _enroll(db, p, user, None, None)
    db.commit()
    _push_path_xapi(request, update, user, p)
    ref = audit.emit(db, "PATH_ENROLLED", actor=user.id, target=p.id)
    return ok(path_out(db, p, user), audit_ref=ref)


@router.post("/{path_id}/assign")
def assign(path_id: str, body: AssignIn, request: Request, user: User = Depends(manager), db: Session = Depends(get_db)):
    p = _load(db, path_id, user)
    learners = []
    for lid in dict.fromkeys(body.learner_ids):
        u = db.get(User, lid)
        if not u or u.deleted or not u.active or (user.role == Role.MANAGER and u.team != user.team):
            raise HTTPException(404, f"Learner {lid} not found in your team")
        learners.append(u)
    for u in learners:
        _, update = _enroll(db, p, u, user.id, body.due_date)
        due = f" Due {body.due_date.date().isoformat()}." if body.due_date else ""
        notify(db, u.id, "path_assigned", f"New learning path: {p.title}", f"Assigned by {user.name}.{due}", f"/paths/{p.id}")
        _push_path_xapi(request, update, u, p)
    db.commit()
    ref = audit.emit(db, "PATH_ASSIGNED", actor=user.id, target=p.id, detail=f"{len(learners)} learners")
    return ok({"assigned": len(learners)}, audit_ref=ref)


@router.get("/{path_id}/progress")
def team_progress(path_id: str, user: User = Depends(manager), db: Session = Depends(get_db)):
    """Everyone enrolled (managers: their team), with per-step status."""
    p = _load(db, path_id, user)
    steps = svc.steps_of(db, p.id)
    out = []
    for enr, u in db.exec(select(PathEnrollment, User).join(User, User.id == PathEnrollment.user_id)
                          .where(PathEnrollment.path_id == p.id, User.deleted == False)).all():  # noqa: E712
        if user.role == Role.MANAGER and u.team != user.team:
            continue
        prog = svc.progress(db, p, u.id, steps)
        out.append({"learner": {"id": u.id, "name": u.name, "team": u.team}, "status": enr.status,
                    "due_date": enr.due_date.isoformat() if enr.due_date else None,
                    "overdue": bool(enr.due_date and enr.status != "COMPLETED" and enr.due_date.replace(tzinfo=None) < datetime.now(timezone.utc).replace(tzinfo=None)),
                    "passed": prog["passed"], "total": prog["total"], "percent": prog["percent"],
                    "average_score": prog["average_score"],
                    "steps": [{"state": s["state"], "best_score": s["best_score"]} for s in prog["steps"]]})
    return ok(sorted(out, key=lambda r: (-r["percent"], r["learner"]["name"])))

"""Manager-assigned practice with target scores and due dates."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import audit
from ..db import get_db
from ..models import Assignment, Role, RoleplaySession, Scenario, User
from ..responses import ok
from ..security import current_user, require_role

router = APIRouter(prefix="/api/v1/assignments", tags=["assignments"])


class AssignIn(BaseModel):
    scenario_id: str
    learner_ids: list[str] = Field(min_length=1)
    due_date: Optional[datetime] = None
    min_score: int = Field(default=70, ge=0, le=100)
    note: str = ""


def _out(a: Assignment, db: Session) -> dict:
    s = db.get(Scenario, a.scenario_id)
    learner = db.get(User, a.learner_id)
    by = db.get(User, a.assigned_by)
    d = a.model_dump(mode="json")
    d.update(scenario_title=s.title if s else "", learner_name=learner.name if learner else "",
             assigned_by_name=by.name if by else "")
    return d


@router.post("")
def assign(body: AssignIn, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)), db: Session = Depends(get_db)):
    """Assign a scenario to one or more learners."""
    if not db.get(Scenario, body.scenario_id):
        raise HTTPException(404, "Scenario not found")
    created = []
    for lid in body.learner_ids:
        learner = db.get(User, lid)
        if not learner:
            raise HTTPException(404, f"Learner {lid} not found")
        if user.role == Role.MANAGER and learner.team != user.team:
            raise HTTPException(403, f"{learner.name} is not in your team")
        a = Assignment(scenario_id=body.scenario_id, learner_id=lid, assigned_by=user.id,
                       due_date=body.due_date, min_score=body.min_score, note=body.note)
        db.add(a)
        created.append(a)
    db.commit()
    ref = audit.emit(db, "ASSIGNMENT_CREATED", actor=user.id, target=body.scenario_id,
                     detail=f"learners={','.join(body.learner_ids)}")
    return ok([_out(a, db) for a in created], audit_ref=ref)


@router.get("")
def list_assignments(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Learners see their own; managers see their team's; admins see all."""
    q = select(Assignment)
    if user.role == Role.LEARNER:
        q = q.where(Assignment.learner_id == user.id)
    rows = db.exec(q.order_by(Assignment.created_at.desc())).all()
    if user.role == Role.MANAGER:
        team = {u.id for u in db.exec(select(User).where(User.team == user.team)).all()}
        rows = [a for a in rows if a.learner_id in team]
    return ok([_out(a, db) for a in rows])


@router.delete("/{assignment_id}")
def delete_assignment(assignment_id: str, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)),
                      db: Session = Depends(get_db)):
    """Remove an assignment."""
    a = db.get(Assignment, assignment_id)
    if not a:
        raise HTTPException(404, "Assignment not found")
    for rs in db.exec(select(RoleplaySession).where(RoleplaySession.assignment_id == a.id)).all():
        rs.assignment_id = None  # keep the learner's history, detach from the assignment
        db.add(rs)
    db.delete(a)
    db.commit()
    return ok({"deleted": assignment_id}, audit_ref=audit.emit(db, "ASSIGNMENT_DELETED", actor=user.id, target=assignment_id))

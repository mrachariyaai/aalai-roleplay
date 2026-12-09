"""Manager review & coaching: comments on transcript lines, review sign-off with an optional score adjustment."""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select

from .. import audit
from ..db import get_db
from ..models import (Assignment, ReviewComment, Role, RoleplaySession, Scenario, SessionReview, Turn, User,
                      utcnow)
from ..responses import ok
from ..security import current_user, require_role
from ..services import compliance, engagement, paths, scoring
from ..services.certificates import resync_scenario_certificate
from ..services.notify import notify
from .sessions import _load_owned

router = APIRouter(prefix="/api/v1", tags=["reviews"])
KINDS = ("comment", "praise", "improve")


def _is_reviewer(db: Session, user: User, rs: RoleplaySession) -> bool:
    if user.id == rs.user_id:
        return False
    owner = db.get(User, rs.user_id)
    return user.role == Role.ADMIN or (user.role == Role.MANAGER and owner is not None and owner.team == user.team)


def comment_out(c: ReviewComment, authors: dict[str, User]) -> dict[str, Any]:
    a = authors.get(c.author_id)
    return {"id": c.id, "turn_id": c.turn_id, "kind": c.kind, "body": c.body, "created_at": c.created_at.isoformat(),
            "author": {"id": c.author_id, "name": a.name if a else "", "role": a.role if a else ""}}


def review_out(r: Optional[SessionReview], db: Session) -> Optional[dict[str, Any]]:
    if not r:
        return None
    who = db.get(User, r.reviewer_id)
    return {"reviewer": {"id": r.reviewer_id, "name": who.name if who else ""}, "ai_score": r.ai_score,
            "adjusted_score": r.adjusted_score, "reason": r.reason, "summary": r.summary,
            "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat()}


@router.get("/sessions/{session_id}/review")
def get_review(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rs = _load_owned(db, session_id, user, allow_reviewers=True)
    comments = db.exec(select(ReviewComment).where(ReviewComment.session_id == rs.id).order_by(ReviewComment.created_at)).all()
    authors = {u.id: u for u in db.exec(select(User).where(User.id.in_({c.author_id for c in comments}))).all()} if comments else {}
    return ok({"review": review_out(db.get(SessionReview, rs.id), db),
               "comments": [comment_out(c, authors) for c in comments],
               "can_review": _is_reviewer(db, user, rs) and rs.status == "COMPLETED"})


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    turn_id: Optional[int] = None
    kind: str = "comment"


@router.post("/sessions/{session_id}/comments")
def add_comment(session_id: str, body: CommentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The learner and their reviewers can comment; a comment can be pinned to one transcript line."""
    rs = _load_owned(db, session_id, user, allow_reviewers=True)
    if body.kind not in KINDS:
        raise HTTPException(400, f"kind must be one of {', '.join(KINDS)}")
    if body.turn_id is not None:
        t = db.get(Turn, body.turn_id)
        if not t or t.session_id != rs.id:
            raise HTTPException(400, "turn_id does not belong to this session")
    c = ReviewComment(session_id=rs.id, turn_id=body.turn_id, author_id=user.id, kind=body.kind, body=body.body.strip())
    db.add(c)
    s = db.get(Scenario, rs.scenario_id)
    title = s.title if s else "your session"
    if user.id != rs.user_id:
        notify(db, rs.user_id, "comment", f"{user.name} commented on {title}", body.body[:140], f"/report/{rs.id}")
    else:  # learner replied: tell everyone who reviewed or commented before
        others = {x.author_id for x in db.exec(select(ReviewComment).where(ReviewComment.session_id == rs.id)).all()}
        if (r := db.get(SessionReview, rs.id)):
            others.add(r.reviewer_id)
        for uid in others - {user.id}:
            notify(db, uid, "comment", f"{user.name} replied on {title}", body.body[:140], f"/report/{rs.id}")
    db.commit()
    ref = audit.emit(db, "REVIEW_COMMENT_ADDED", actor=user.id, target=c.id, session_id=rs.id)
    return ok(comment_out(c, {user.id: user}), audit_ref=ref)


@router.delete("/sessions/{session_id}/comments/{comment_id}")
def delete_comment(session_id: str, comment_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rs = _load_owned(db, session_id, user, allow_reviewers=True)
    c = db.get(ReviewComment, comment_id)
    if not c or c.session_id != rs.id:
        raise HTTPException(404, "Comment not found")
    if c.author_id != user.id and user.role != Role.ADMIN:
        raise HTTPException(403, "Only the author can delete a comment")
    db.delete(c)
    db.commit()
    return ok({"deleted": comment_id}, audit_ref=audit.emit(db, "REVIEW_COMMENT_DELETED", actor=user.id, target=comment_id,
                                                            session_id=rs.id))


class ReviewIn(BaseModel):
    summary: str = Field(default="", max_length=4000)
    adjusted_score: Optional[float] = Field(default=None, ge=0, le=100)  # None = keep the AI score
    reason: str = Field(default="", max_length=1000)


def _ai_score(rs: RoleplaySession) -> float:
    """The AI's score before any compliance cap (the cap is re-applied to whatever the reviewer settles on)."""
    sc = (json.loads(rs.evaluation_json or "{}").get("scoring") or {})
    return float(sc.get("uncapped_overall", rs.overall_score or 0))


def apply_score(db: Session, rs: RoleplaySession, new_score: float, review: dict[str, Any]) -> list[dict[str, Any]]:
    """Set the session's final score and propagate it: level/pass, assignment, certificate, learning paths."""
    ev = json.loads(rs.evaluation_json or "{}")
    sc = ev.setdefault("scoring", {})
    pass_mark = int(sc.get("pass_mark") or scoring.DEFAULT_PASS_MARK)
    new_score = round(float(new_score), 1)
    sc.update({"overall": new_score, "uncapped_overall": new_score, "pass_mark": pass_mark})
    compliance.apply_to_scoring(sc, ev.get("compliance"))  # a broken critical rule still fails the attempt
    new_score = sc["overall"]
    ev["overall_score"] = new_score
    ev["review"] = review
    rs.overall_score = new_score
    rs.evaluation_json = json.dumps(ev, ensure_ascii=False)
    db.add(rs)
    db.flush()
    if rs.assignment_id and (a := db.get(Assignment, rs.assignment_id)):
        scores = [r.overall_score or 0 for r in db.exec(select(RoleplaySession).where(
            RoleplaySession.assignment_id == a.id, RoleplaySession.status == "COMPLETED")).all()]
        a.status = "PASSED" if any(x >= a.min_score for x in scores) else "ATTEMPTED"
        db.add(a)
    events: list[dict[str, Any]] = []
    if (res := resync_scenario_certificate(db, rs.user_id, rs.scenario_id, "Score adjusted on manager review")):
        events.append({"type": "certificate", "action": res[1], "code": res[0].code})
    for u in paths.on_scored(db, rs.user_id, rs.scenario_id):
        u.pop("_cert", None)
        events.append({"type": "path", **u})
    db.flush()
    if (learner := db.get(User, rs.user_id)):
        for b in engagement.award(db, learner, rs.id):
            events.append({"type": "badge", **b})
    return events


@router.put("/sessions/{session_id}/review")
def put_review(session_id: str, body: ReviewIn, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)),
               db: Session = Depends(get_db)):
    """Sign off a session. Adjusting the score needs a reason; the AI score is kept alongside."""
    rs = _load_owned(db, session_id, user, allow_reviewers=True)
    if not _is_reviewer(db, user, rs):
        raise HTTPException(403, "You cannot review your own session")
    if rs.status != "COMPLETED" or rs.overall_score is None:
        raise HTTPException(409, "Only completed sessions can be reviewed")
    r = db.get(SessionReview, rs.id)
    ai_score = r.ai_score if r else _ai_score(rs)
    if body.adjusted_score is not None and round(body.adjusted_score, 1) != round(ai_score, 1) and not body.reason.strip():
        raise HTTPException(400, {"code": "REASON_REQUIRED", "message": "Give a reason when you change the AI score."})
    if r is None:
        r = SessionReview(session_id=rs.id, reviewer_id=user.id, ai_score=ai_score)
    r.reviewer_id, r.summary, r.updated_at = user.id, body.summary.strip(), utcnow()
    adjusted = body.adjusted_score if body.adjusted_score is not None and round(body.adjusted_score, 1) != round(ai_score, 1) else None
    r.adjusted_score, r.reason = (round(adjusted, 1) if adjusted is not None else None), (body.reason.strip() if adjusted is not None else "")
    db.add(r)
    final = adjusted if adjusted is not None else ai_score
    events = apply_score(db, rs, final, {"reviewer": user.name, "ai_score": ai_score, "adjusted_score": r.adjusted_score,
                                         "reason": r.reason, "summary": r.summary, "reviewed_at": r.updated_at.isoformat()})
    s = db.get(Scenario, rs.scenario_id)
    msg = (f"Score adjusted from {round(ai_score)} to {round(adjusted)}. " if adjusted is not None else "") + (r.summary[:200] or "")
    notify(db, rs.user_id, "review", f"{user.name} reviewed your {s.title if s else 'session'}", msg, f"/report/{rs.id}")
    db.commit()
    ref = audit.emit(db, "SESSION_REVIEWED", actor=user.id, target=rs.user_id, session_id=rs.id,
                     detail=f"ai={ai_score} final={final}" + (f" reason={r.reason[:200]}" if adjusted is not None else ""))
    return ok({"review": review_out(r, db), "overall_score": rs.overall_score, "events": events}, audit_ref=ref)


@router.get("/reviews")
def review_queue(status: str = "pending", user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)),
                 db: Session = Depends(get_db)):
    """Completed sessions of the manager's team (admins: everyone), newest first: pending, reviewed or all."""
    q = select(RoleplaySession, User).join(User, User.id == RoleplaySession.user_id).where(
        RoleplaySession.status == "COMPLETED", RoleplaySession.user_id != user.id, User.deleted == False)  # noqa: E712
    if user.role == Role.MANAGER:
        q = q.where(User.team == user.team)
    rows = db.exec(q.order_by(RoleplaySession.ended_at.desc()).limit(300)).all()
    reviewed = {r.session_id: r for r in db.exec(select(SessionReview)).all()}
    counts = dict(db.exec(select(ReviewComment.session_id, func.count()).group_by(ReviewComment.session_id)).all())
    scen = {s.id: s for s in db.exec(select(Scenario)).all()}
    out = []
    for rs, u in rows:
        r = reviewed.get(rs.id)
        if (status == "pending" and r) or (status == "reviewed" and not r):
            continue
        s = scen.get(rs.scenario_id)
        out.append({"session_id": rs.id, "learner": {"id": u.id, "name": u.name, "team": u.team},
                    "scenario": {"id": rs.scenario_id, "title": s.title if s else ""},
                    "ended_at": rs.ended_at.isoformat() if rs.ended_at else None, "overall_score": rs.overall_score,
                    "passed": rs.overall_score is not None and rs.overall_score >= scoring.DEFAULT_PASS_MARK,
                    "comments": counts.get(rs.id, 0), "reviewed": bool(r),
                    "ai_score": r.ai_score if r else rs.overall_score, "adjusted": bool(r and r.adjusted_score is not None)})
    return ok(out[:100])

"""Engagement: streaks, weekly goals, badges, opt-in leaderboards and challenges."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import audit
from ..db import get_db
from ..models import Challenge, ChallengeEntry, Role, Scenario, User, utcnow
from ..responses import ok
from ..security import current_user, require_role
from ..services import engagement as svc
from ..services.notify import notify
from .scenarios import CATEGORIES

router = APIRouter(prefix="/api/v1/engagement", tags=["engagement"])
manager = require_role(Role.MANAGER, Role.ADMIN)


class PrefsIn(BaseModel):
    weekly_goal: Optional[int] = Field(default=None, ge=1, le=21)
    leaderboard_opt_in: Optional[bool] = None


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if svc.award(db, user):  # catches anything earned outside a scored session (e.g. a goal change)
        db.commit()
    return ok(svc.summary(db, user))


@router.patch("/me")
def update_prefs(body: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.weekly_goal is not None:
        user.weekly_goal = body.weekly_goal
    if body.leaderboard_opt_in is not None and body.leaderboard_opt_in != user.leaderboard_opt_in:
        user.leaderboard_opt_in = body.leaderboard_opt_in
        audit.emit(db, "LEADERBOARD_OPT_IN" if body.leaderboard_opt_in else "LEADERBOARD_OPT_OUT", actor=user.id,
                   target=user.id, commit=False)
    db.add(user)
    db.commit()
    return ok(svc.summary(db, user))


@router.get("/leaderboard")
def leaderboard(period: Literal["week", "month", "all"] = "week", scope: Literal["team", "org"] = "team",
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    return ok(svc.leaderboard(db, user, period, scope))


@router.get("/team")
def team(user: User = Depends(manager), db: Session = Depends(get_db)):
    q = select(User).where(User.active == True, User.deleted == False, User.role == Role.LEARNER)  # noqa: E712
    if user.role == Role.MANAGER:
        q = q.where(User.team == user.team)
    return ok(svc.team_overview(db, list(db.exec(q).all())))


# ── challenges ──────────────────────────────────────────────────────────────────

class ChallengeIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(default="", max_length=1000)
    metric: Literal["sessions", "xp", "best_score", "avg_score"] = "sessions"
    target: Optional[float] = Field(default=None, gt=0, le=1000)
    scenario_id: Optional[str] = None
    category: Optional[str] = None
    team: Optional[str] = None  # admins may leave empty for the whole organisation
    starts_at: Optional[datetime] = None
    ends_at: datetime
    notify_team: bool = True


def _visible(ch: Challenge, user: User) -> bool:
    return user.role == Role.ADMIN or ch.team is None or ch.team == user.team


def challenge_out(db: Session, ch: Challenge, user: User, with_standings: bool = False) -> dict[str, Any]:
    now = utcnow()
    start, end = svc.aware(ch.starts_at), svc.aware(ch.ends_at)
    rows = svc.standings(db, ch)
    me = next((r for r in rows if r["user_id"] == user.id), None)
    scn = db.get(Scenario, ch.scenario_id) if ch.scenario_id else None
    d = {"id": ch.id, "title": ch.title, "description": ch.description, "metric": ch.metric,
         "metric_label": svc.METRICS[ch.metric], "target": ch.target, "scenario_id": ch.scenario_id,
         "scenario_title": scn.title if scn else None, "category": ch.category,
         "category_label": CATEGORIES.get(ch.category or "", ch.category), "team": ch.team,
         "starts_at": start.isoformat(), "ends_at": end.isoformat(),
         "status": "upcoming" if now < start else "ended" if now > end else "live",
         "participants": len(rows), "joined": me is not None, "me": me,
         "leader": next((r for r in rows if r["rank"] == 1), None),
         "can_edit": user.role == Role.ADMIN or ch.created_by == user.id}
    if with_standings:
        d["standings"] = rows
    return d


def _load(db: Session, cid: str, user: User) -> Challenge:
    ch = db.get(Challenge, cid)
    if not ch or not _visible(ch, user):
        raise HTTPException(404, "Challenge not found")
    return ch


@router.get("/challenges")
def list_challenges(user: User = Depends(current_user), db: Session = Depends(get_db)):
    cutoff = utcnow() - timedelta(days=30)
    rows = [ch for ch in db.exec(select(Challenge).order_by(Challenge.ends_at.desc())).all()
            if _visible(ch, user) and svc.aware(ch.ends_at) >= cutoff]
    order = {"live": 0, "upcoming": 1, "ended": 2}
    out = [challenge_out(db, ch, user) for ch in rows]
    out.sort(key=lambda c: (order[c["status"]], c["ends_at"]))
    return ok(out)


@router.get("/challenges/{cid}")
def get_challenge(cid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return ok(challenge_out(db, _load(db, cid, user), user, with_standings=True))


@router.post("/challenges")
def create_challenge(body: ChallengeIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    start = body.starts_at or utcnow()
    start, end = svc.aware(start), svc.aware(body.ends_at)
    if end <= start:
        raise HTTPException(400, "The challenge must end after it starts")
    if end - start > timedelta(days=92):
        raise HTTPException(400, "Challenges can run for at most three months")
    if body.scenario_id and not db.get(Scenario, body.scenario_id):
        raise HTTPException(400, "Unknown scenario")
    if body.category and body.category not in CATEGORIES:
        raise HTTPException(400, "Unknown category")
    if body.metric in ("best_score", "avg_score") and body.target and body.target > 100:
        raise HTTPException(400, "A score target must be 100 or less")
    team = (body.team or None) if user.role == Role.ADMIN else user.team
    ch = Challenge(title=body.title.strip(), description=body.description.strip(), metric=body.metric, target=body.target,
                   scenario_id=body.scenario_id or None, category=body.category or None, team=team,
                   starts_at=start.astimezone(timezone.utc), ends_at=end.astimezone(timezone.utc), created_by=user.id)
    db.add(ch)
    if body.notify_team:
        q = select(User).where(User.active == True, User.deleted == False, User.id != user.id)  # noqa: E712
        if team:
            q = q.where(User.team == team)
        for u in db.exec(q).all():
            notify(db, u.id, "challenge", f"🏁 New challenge: {ch.title}",
                   f"{svc.METRICS[ch.metric]} until {end.astimezone(svc.tz()).strftime('%d %b')}. Join to compete.",
                   f"/engagement?challenge={ch.id}")
    db.commit()
    ref = audit.emit(db, "CHALLENGE_CREATED", actor=user.id, target=ch.id, detail=f"{ch.metric} team={team or 'all'}")
    return ok(challenge_out(db, ch, user, with_standings=True), audit_ref=ref)


@router.delete("/challenges/{cid}")
def delete_challenge(cid: str, user: User = Depends(manager), db: Session = Depends(get_db)):
    ch = _load(db, cid, user)
    if not (user.role == Role.ADMIN or ch.created_by == user.id):
        raise HTTPException(403, "Only the creator or an admin can delete a challenge")
    for e in db.exec(select(ChallengeEntry).where(ChallengeEntry.challenge_id == cid)).all():
        db.delete(e)
    db.delete(ch)
    db.commit()
    return ok({"deleted": cid}, audit_ref=audit.emit(db, "CHALLENGE_DELETED", actor=user.id, target=cid))


@router.post("/challenges/{cid}/join")
def join(cid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ch = _load(db, cid, user)
    if svc.aware(ch.ends_at) < utcnow():
        raise HTTPException(400, "This challenge has ended")
    if not db.get(ChallengeEntry, (cid, user.id)):
        db.add(ChallengeEntry(challenge_id=cid, user_id=user.id))
        db.commit()
    return ok(challenge_out(db, ch, user, with_standings=True))


@router.post("/challenges/{cid}/leave")
def leave(cid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ch = _load(db, cid, user)
    if (e := db.get(ChallengeEntry, (cid, user.id))):
        db.delete(e)
        db.commit()
    return ok(challenge_out(db, ch, user, with_standings=True))

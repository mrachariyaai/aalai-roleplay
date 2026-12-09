"""Learner progress and manager/team analytics."""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Optional

from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ..db import get_db
from ..models import AuditEvent, Role, RoleplaySession, Scenario, User
from ..responses import ok
from ..security import current_user, require_role

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _avg(xs: list[float]) -> Optional[float]:
    return round(sum(xs) / len(xs), 1) if xs else None


def _criteria_avgs(sessions: list[RoleplaySession]) -> dict[str, float]:
    acc: dict[str, list[float]] = defaultdict(list)
    for r in sessions:
        if r.evaluation_json:
            for c in json.loads(r.evaluation_json).get("criteria", []):
                acc[c["name"]].append(float(c.get("score", 0)))
    return {k: _avg(v) for k, v in sorted(acc.items())}


def _summary(sessions: list[RoleplaySession]) -> dict[str, Any]:
    scores = [r.overall_score for r in sessions if r.overall_score is not None]
    minutes = 0.0
    for r in sessions:
        if r.metrics_json:
            minutes += json.loads(r.metrics_json).get("duration_seconds", 0) / 60
    return {"sessions": len(sessions), "avg_score": _avg(scores), "best_score": max(scores) if scores else None,
            "practice_minutes": round(minutes, 1)}


@router.get("/me")
def my_progress(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Personal dashboard: score trend, skill radar, category breakdown."""
    sessions = list(db.exec(select(RoleplaySession).where(
        RoleplaySession.user_id == user.id, RoleplaySession.status == "COMPLETED").order_by(RoleplaySession.started_at)).all())
    scen = {s.id: s for s in db.exec(select(Scenario)).all()}
    by_cat: dict[str, list[float]] = defaultdict(list)
    for r in sessions:
        if r.overall_score is not None and r.scenario_id in scen:
            by_cat[scen[r.scenario_id].category].append(r.overall_score)
    skills = _criteria_avgs(sessions)
    weakest = sorted(skills.items(), key=lambda kv: kv[1] or 0)[:3]
    return ok({
        **_summary(sessions),
        "trend": [{"date": r.started_at.isoformat(), "score": r.overall_score,
                   "scenario": scen[r.scenario_id].title if r.scenario_id in scen else ""} for r in sessions][-30:],
        "skills": skills,
        "focus_areas": [k for k, _ in weakest],
        "by_category": {k: _avg(v) for k, v in by_cat.items()},
    })


@router.get("/team")
def team_analytics(user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)), db: Session = Depends(get_db)):
    """Manager dashboard: leaderboard, per-scenario difficulty, team skill gaps."""
    uq = select(User)
    if user.role == Role.MANAGER:
        uq = uq.where(User.team == user.team)
    users = {u.id: u for u in db.exec(uq).all()}
    sessions = [r for r in db.exec(select(RoleplaySession).where(RoleplaySession.status == "COMPLETED")).all()
                if r.user_id in users]
    scen = {s.id: s for s in db.exec(select(Scenario)).all()}

    per_user: dict[str, list[RoleplaySession]] = defaultdict(list)
    per_scn: dict[str, list[float]] = defaultdict(list)
    for r in sessions:
        per_user[r.user_id].append(r)
        if r.overall_score is not None:
            per_scn[r.scenario_id].append(r.overall_score)

    leaderboard = []
    for uid, u in users.items():
        rs = per_user.get(uid, [])
        s = _summary(rs)
        leaderboard.append({"user_id": uid, "name": u.name, "team": u.team, "role": u.role, **s,
                            "last_active": max((r.started_at for r in rs), default=None)})
    leaderboard.sort(key=lambda x: (x["avg_score"] or -1, x["sessions"]), reverse=True)
    for row in leaderboard:
        row["last_active"] = row["last_active"].isoformat() if row["last_active"] else None

    recent = sorted(sessions, key=lambda r: r.started_at, reverse=True)[:20]
    return ok({
        **_summary(sessions),
        "active_learners": sum(1 for v in per_user.values() if v),
        "total_learners": len(users),
        "leaderboard": leaderboard,
        "scenarios": sorted([{"scenario_id": k, "title": scen[k].title if k in scen else k,
                              "attempts": len(v), "avg_score": _avg(v)} for k, v in per_scn.items()],
                            key=lambda x: x["avg_score"] or 0),
        "skill_gaps": _criteria_avgs(sessions),
        "recent_sessions": [{"id": r.id, "learner": users[r.user_id].name,
                             "scenario": scen[r.scenario_id].title if r.scenario_id in scen else "",
                             "score": r.overall_score, "date": r.started_at.isoformat()} for r in recent],
    })


@router.get("/audit")
def audit_log(limit: int = 100, user: User = Depends(require_role(Role.ADMIN)), db: Session = Depends(get_db)):
    """Admin: recent audit trail."""
    rows = db.exec(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(min(limit, 500))).all()
    return ok([r.model_dump(mode="json") for r in rows])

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
from ..services import llm, scoring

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


def _session_competencies(r: RoleplaySession) -> dict[str, float]:
    ev = json.loads(r.evaluation_json) if r.evaluation_json else {}
    return ev.get("competencies") or scoring.competency_scores(ev)


def _competency_profile(sessions: list[RoleplaySession], recent: int = 5) -> dict[str, dict[str, Any]]:
    """Per competency: average of the most recent `recent` sessions (current ability), trend and level."""
    series: dict[str, list[float]] = defaultdict(list)
    for r in sorted(sessions, key=lambda x: x.started_at):
        for k, v in _session_competencies(r).items():
            series[k].append(v)
    out = {}
    for k, vals in series.items():
        cur = _avg(vals[-recent:])
        prev = _avg(vals[-2 * recent:-recent]) if len(vals) > recent else (vals[0] if len(vals) > 1 else None)
        out[k] = {"label": scoring.COMPETENCIES[k]["label"], "score": cur, "level": scoring.level_for(cur),
                  "sessions": len(vals), "trend": round(cur - prev, 1) if cur is not None and prev is not None else None}
    return dict(sorted(out.items(), key=lambda kv: kv[1]["score"] or 0))


def _summary(sessions: list[RoleplaySession]) -> dict[str, Any]:
    scores = [r.overall_score for r in sessions if r.overall_score is not None]
    minutes = 0.0
    for r in sessions:
        if r.metrics_json:
            minutes += json.loads(r.metrics_json).get("duration_seconds", 0) / 60
    return {"sessions": len(sessions), "avg_score": _avg(scores), "best_score": max(scores) if scores else None,
            "practice_minutes": round(minutes, 1)}


@router.get("/me")
async def my_progress(user: User = Depends(current_user), db: Session = Depends(get_db)):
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
    profile = _competency_profile(sessions)
    passed = {r.scenario_id for r in sessions if (r.overall_score or 0) >= scoring.DEFAULT_PASS_MARK}
    library = [s for s in scen.values() if s.is_published]
    plan = []
    for key, c in list(profile.items())[:3]:
        if (c["score"] or 0) >= 80:
            continue
        comp = scoring.COMPETENCIES[key]
        recs = [s for s in library if key in {r.get("competency") or scoring.map_competency(r.get("name", ""), r.get("description", ""))
                                              for r in s.rubric}]
        recs.sort(key=lambda s: (s.id in passed, {"easy": 0, "medium": 1, "hard": 2}.get(s.difficulty, 1)))
        plan.append({"competency": key, "label": comp["label"], "score": c["score"], "level": c["level"],
                     "technique": dict(comp["techniques"][0]), "drill": comp["drill"],
                     "recommended": [{"id": s.id, "title": s.title, "difficulty": s.difficulty} for s in recs[:2]]})
    lang = user.preferred_language or "en-IN"
    if plan and not lang.startswith("en"):
        refs = [(p, "label") for p in plan] + [(p["technique"], "how") for p in plan] + [(p, "drill") for p in plan]
        for (d, k), v in zip(refs, await llm.translate_texts([d[k] for d, k in refs], lang)):
            d[k] = v
    recent_scores = [r.overall_score for r in sessions[-5:] if r.overall_score is not None]
    overall_now = _avg(recent_scores)
    return ok({
        **_summary(sessions),
        "trend": [{"date": r.started_at.isoformat(), "score": r.overall_score,
                   "scenario": scen[r.scenario_id].title if r.scenario_id in scen else ""} for r in sessions][-30:],
        "skills": skills,
        "focus_areas": [k for k, _ in weakest],
        "competencies": profile,
        "current_score": overall_now,
        "level": scoring.level_for(overall_now),
        "development_plan": plan,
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
        "competency_gaps": _competency_profile(sessions, recent=10_000),
        "heatmap": [{"user_id": uid, "name": users[uid].name,
                     "competencies": {k: v["score"] for k, v in _competency_profile(rs_).items()}}
                    for uid, rs_ in per_user.items() if rs_],
        "recent_sessions": [{"id": r.id, "learner": users[r.user_id].name,
                             "scenario": scen[r.scenario_id].title if r.scenario_id in scen else "",
                             "score": r.overall_score, "date": r.started_at.isoformat()} for r in recent],
    })


@router.get("/audit")
def audit_log(limit: int = 100, user: User = Depends(require_role(Role.ADMIN)), db: Session = Depends(get_db)):
    """Admin: recent audit trail."""
    rows = db.exec(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(min(limit, 500))).all()
    return ok([r.model_dump(mode="json") for r in rows])


@router.get("/framework")
async def framework(lang: Optional[str] = None, user: User = Depends(current_user)):
    """The scoring model: weights, levels, competencies with techniques (optionally translated)."""
    comps = {k: {"label": v["label"], "description": v["description"], "techniques": [dict(t) for t in v["techniques"]], "drill": v["drill"]}
             for k, v in scoring.COMPETENCIES.items()}
    target = lang or user.preferred_language or "en-IN"
    if not target.startswith("en"):
        refs = [(c, f) for c in comps.values() for f in ("label", "description", "drill")]
        refs += [(t, "how") for c in comps.values() for t in c["techniques"]]
        for (d, k), v in zip(refs, await llm.translate_texts([d[k] for d, k in refs], target)):
            d[k] = v
    return ok({"weights": scoring.WEIGHTS, "levels": [{"min": f, "name": n} for f, n in scoring.LEVELS],
               "outcome_points": scoring.OUTCOME_POINTS, "pass_mark": scoring.DEFAULT_PASS_MARK,
               "hint_penalty": scoring.HINT_PENALTY, "competencies": comps,
               "talk_ratio_targets": scoring.TALK_RATIO_TARGETS})

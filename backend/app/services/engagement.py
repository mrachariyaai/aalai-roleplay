"""Engagement: practice streaks, weekly goals, XP, badges, opt-in leaderboards and challenges.

Everything is derived from completed roleplay sessions, so it can be recomputed at any time. Only badges are stored
(so the moment a badge was earned is kept and the learner is notified once)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from ..config import settings
from ..models import (Challenge, ChallengeEntry, PathEnrollment, RoleplaySession, Scenario, User, UserBadge, utcnow)
from . import scoring
from .notify import notify

BADGE_XP = 25


def tz() -> ZoneInfo:
    try:
        return ZoneInfo(settings.app_timezone)
    except Exception:  # unknown zone name: fall back to UTC rather than failing every request
        return ZoneInfo("UTC")


def aware(dt: datetime) -> datetime:
    """SQLite returns naive datetimes; they are stored as UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def local_day(dt: datetime) -> date:
    return aware(dt).astimezone(tz()).date()


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())  # Monday


def session_xp(score: Optional[float]) -> int:
    """10 for finishing, up to 10 more for the score, 5 more for passing."""
    s = score or 0
    return 10 + int(s / 10 + 0.5) + (5 if s >= scoring.DEFAULT_PASS_MARK else 0)


@dataclass
class Done:
    id: str
    scenario_id: str
    category: str
    language: str
    score: float
    ended: datetime
    day: date
    curveball: bool
    minutes: float


def completed(db: Session, user_ids: Iterable[str], since: Optional[datetime] = None) -> dict[str, list[Done]]:
    """Completed sessions per user, oldest first."""
    ids = list(set(user_ids))
    out: dict[str, list[Done]] = defaultdict(list)
    if not ids:
        return out
    q = (select(RoleplaySession, Scenario.category).join(Scenario, Scenario.id == RoleplaySession.scenario_id)
         .where(RoleplaySession.user_id.in_(ids), RoleplaySession.status == "COMPLETED", RoleplaySession.ended_at != None))  # noqa: E711
    if since:
        q = q.where(RoleplaySession.ended_at >= since)
    for rs, cat in db.exec(q.order_by(RoleplaySession.ended_at)).all():
        mins = (aware(rs.ended_at) - aware(rs.started_at)).total_seconds() / 60
        out[rs.user_id].append(Done(rs.id, rs.scenario_id, cat, rs.language, rs.overall_score or 0, aware(rs.ended_at),
                                    local_day(rs.ended_at), bool(rs.curveball), max(0.0, min(mins, 120))))
    return out


def streaks(days: set[date], today: date) -> tuple[int, int]:
    """(current, longest) run of consecutive practice days. The current streak survives until today ends."""
    longest = run = 0
    prev = None
    for d in sorted(days):
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        longest, prev = max(longest, run), d
    cur, d = 0, today if today in days else today - timedelta(days=1)
    while d in days:
        cur, d = cur + 1, d - timedelta(days=1)
    return cur, longest


def goal_weeks(sessions: list[Done], goal: int, today: date) -> int:
    """Weeks in a row the weekly goal was met, counting this week only once it is met."""
    per_week: dict[date, int] = defaultdict(int)
    for s in sessions:
        per_week[week_start(s.day)] += 1
    w, n = week_start(today), 0
    if per_week.get(w, 0) < goal:
        w -= timedelta(days=7)
    while per_week.get(w, 0) >= goal:
        n, w = n + 1, w - timedelta(days=7)
    return n


@dataclass
class Badge:
    key: str
    icon: str
    title: str
    description: str
    check: Callable[[dict[str, Any]], bool]


BADGES = [
    Badge("first_session", "🎬", "First steps", "Complete your first roleplay", lambda s: s["sessions"] >= 1),
    Badge("ten_sessions", "🔟", "Getting serious", "Complete 10 roleplays", lambda s: s["sessions"] >= 10),
    Badge("fifty_sessions", "🏅", "Practice machine", "Complete 50 roleplays", lambda s: s["sessions"] >= 50),
    Badge("first_pass", "✅", "First pass", "Pass a scenario (score 70+)", lambda s: s["best"] >= scoring.DEFAULT_PASS_MARK),
    Badge("high_score", "🎯", "Sharp shooter", "Score 85 or more", lambda s: s["best"] >= 85),
    Badge("top_score", "💎", "Flawless", "Score 95 or more", lambda s: s["best"] >= 95),
    Badge("streak_3", "🔥", "On a roll", "Practise 3 days in a row", lambda s: s["longest_streak"] >= 3),
    Badge("streak_7", "⚡", "Week of fire", "Practise 7 days in a row", lambda s: s["longest_streak"] >= 7),
    Badge("streak_30", "🌋", "Unstoppable", "Practise 30 days in a row", lambda s: s["longest_streak"] >= 30),
    Badge("goal_met", "📅", "Goal getter", "Meet your weekly goal", lambda s: s["best_goal_weeks"] >= 1),
    Badge("goal_4_weeks", "🗓️", "Habit formed", "Meet your weekly goal 4 weeks in a row", lambda s: s["best_goal_weeks"] >= 4),
    Badge("comeback", "📈", "Comeback", "Beat your previous score on a scenario by 15+ points", lambda s: s["comeback"]),
    Badge("curveball", "🎲", "Curveball catcher", "Pass a roleplay that threw you a curveball", lambda s: s["curveball_pass"]),
    Badge("polyglot", "🌐", "Polyglot", "Practise in two or more languages", lambda s: s["languages"] >= 2),
    Badge("all_rounder", "🧭", "All-rounder", "Practise in four different categories", lambda s: s["categories"] >= 4),
    Badge("path_complete", "🏆", "Path finisher", "Complete a learning path", lambda s: s["paths"] >= 1),
    Badge("challenge_win", "👑", "Champion", "Finish first in a challenge", lambda s: s["challenge_wins"] >= 1),
]
BADGE_BY_KEY = {b.key: b for b in BADGES}


def _best_goal_weeks(sessions: list[Done], goal: int) -> int:
    per_week: dict[date, int] = defaultdict(int)
    for s in sessions:
        per_week[week_start(s.day)] += 1
    best = run = 0
    prev = None
    for w in sorted(k for k, v in per_week.items() if v >= goal):
        run = run + 1 if prev and w - prev == timedelta(days=7) else 1
        best, prev = max(best, run), w
    return best


def stats_for(db: Session, user: User, sessions: Optional[list[Done]] = None) -> dict[str, Any]:
    sessions = sessions if sessions is not None else completed(db, [user.id])[user.id]
    today = datetime.now(tz()).date()
    cur, longest = streaks({s.day for s in sessions}, today)
    goal = max(1, user.weekly_goal or 3)
    this_week = [s for s in sessions if week_start(s.day) == week_start(today)]
    prev_by_scn: dict[str, float] = {}
    comeback = False
    for s in sessions:
        if s.scenario_id in prev_by_scn and s.score - prev_by_scn[s.scenario_id] >= 15:
            comeback = True
        prev_by_scn[s.scenario_id] = max(prev_by_scn.get(s.scenario_id, 0), s.score)
    return {
        "sessions": len(sessions),
        "best": max((s.score for s in sessions), default=0),
        "streak": cur, "longest_streak": longest,
        "practised_today": today in {s.day for s in sessions},
        "goal": goal,
        "week_sessions": len(this_week),
        "week_minutes": round(sum(s.minutes for s in this_week)),
        "week_days": sorted({s.day.isoformat() for s in this_week}),
        "goal_met": len(this_week) >= goal,
        "goal_weeks": goal_weeks(sessions, goal, today),
        "best_goal_weeks": _best_goal_weeks(sessions, goal),
        "comeback": comeback,
        "curveball_pass": any(s.curveball and s.score >= scoring.DEFAULT_PASS_MARK for s in sessions),
        "languages": len({s.language for s in sessions}),
        "categories": len({s.category for s in sessions}),
        "paths": len(db.exec(select(PathEnrollment.path_id).where(PathEnrollment.user_id == user.id,
                                                                    PathEnrollment.status == "COMPLETED")).all()),
        "challenge_wins": challenge_wins(db, user.id),
        "session_xp": sum(session_xp(s.score) for s in sessions),
        "week_start": week_start(today).isoformat(),
    }


def award(db: Session, user: User, session_id: Optional[str] = None) -> list[dict[str, Any]]:
    """Grant any badge the learner now qualifies for and notify them. Returns the new badges. Does not commit."""
    have = set(db.exec(select(UserBadge.badge).where(UserBadge.user_id == user.id)).all())
    st = stats_for(db, user)
    new = []
    for b in BADGES:
        if b.key not in have and b.check(st):
            db.add(UserBadge(user_id=user.id, badge=b.key, session_id=session_id))
            notify(db, user.id, "badge", f"{b.icon} Badge earned: {b.title}", b.description, "/engagement")
            new.append(badge_out(b, earned_at=utcnow(), session_id=session_id))
    return new


def badge_out(b: Badge, earned_at: Optional[datetime] = None, session_id: Optional[str] = None) -> dict[str, Any]:
    return {"key": b.key, "icon": b.icon, "title": b.title, "description": b.description,
            "earned": earned_at is not None, "earned_at": aware(earned_at).isoformat() if earned_at else None,
            "session_id": session_id}


def badges_of(db: Session, user_ids: Iterable[str]) -> dict[str, list[UserBadge]]:
    out: dict[str, list[UserBadge]] = defaultdict(list)
    ids = list(set(user_ids))
    if ids:
        for ub in db.exec(select(UserBadge).where(UserBadge.user_id.in_(ids))).all():
            out[ub.user_id].append(ub)
    return out


def summary(db: Session, user: User) -> dict[str, Any]:
    st = stats_for(db, user)
    mine = {ub.badge: ub for ub in badges_of(db, [user.id])[user.id]}
    badges = [badge_out(b, mine[b.key].earned_at if b.key in mine else None, mine[b.key].session_id if b.key in mine else None)
              for b in BADGES]
    return {**st, "xp": st["session_xp"] + BADGE_XP * len(mine), "level": level(st["session_xp"] + BADGE_XP * len(mine)),
            "badges": badges, "badge_count": len(mine), "leaderboard_opt_in": user.leaderboard_opt_in}


def level(xp: int) -> dict[str, Any]:
    """Levels get steadily further apart: level n starts at 50·n·(n−1) XP."""
    n = 1
    while 50 * (n + 1) * n <= xp:
        n += 1
    lo, hi = 50 * n * (n - 1), 50 * (n + 1) * n
    return {"level": n, "xp_into": xp - lo, "xp_needed": hi - lo}


# ── leaderboards ────────────────────────────────────────────────────────────────

def period_start(period: str) -> Optional[datetime]:
    today = datetime.now(tz()).date()
    if period == "week":
        d = week_start(today)
    elif period == "month":
        d = today.replace(day=1)
    else:
        return None
    return datetime(d.year, d.month, d.day, tzinfo=tz()).astimezone(timezone.utc)


def leaderboard(db: Session, viewer: User, period: str = "week", scope: str = "team") -> dict[str, Any]:
    q = select(User).where(User.leaderboard_opt_in == True, User.active == True, User.deleted == False)  # noqa: E712
    if scope == "team":
        q = q.where(User.team == viewer.team)
    users = list(db.exec(q).all())
    since = period_start(period)
    sess = completed(db, [u.id for u in users], since)
    bdg = badges_of(db, [u.id for u in users])
    today = datetime.now(tz()).date()
    all_days = completed(db, [u.id for u in users]) if since else sess
    rows = []
    for u in users:
        mine = sess.get(u.id, [])
        earned = [b for b in bdg.get(u.id, []) if not since or aware(b.earned_at) >= since]
        rows.append({"user_id": u.id, "name": u.name, "team": u.team, "is_me": u.id == viewer.id,
                     "xp": sum(session_xp(s.score) for s in mine) + BADGE_XP * len(earned),
                     "sessions": len(mine), "best_score": max((s.score for s in mine), default=None),
                     "streak": streaks({s.day for s in all_days.get(u.id, [])}, today)[0],
                     "badges": len(bdg.get(u.id, []))})
    rows = [r for r in rows if r["sessions"] or r["xp"] or r["is_me"]]
    rows.sort(key=lambda r: (-r["xp"], -r["sessions"], r["name"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return {"period": period, "scope": scope, "team": viewer.team, "opted_in": viewer.leaderboard_opt_in, "rows": rows[:50],
            "me": next((r for r in rows if r["is_me"]), None)}


# ── challenges ──────────────────────────────────────────────────────────────────

METRICS = {"sessions": "Most roleplays", "xp": "Most XP", "best_score": "Best single score", "avg_score": "Best average score"}


def standings(db: Session, ch: Challenge) -> list[dict[str, Any]]:
    entries = db.exec(select(ChallengeEntry).where(ChallengeEntry.challenge_id == ch.id)).all()
    users = {u.id: u for u in db.exec(select(User).where(User.id.in_([e.user_id for e in entries]))).all()} if entries else {}
    sess = completed(db, users.keys(), aware(ch.starts_at))
    end = aware(ch.ends_at)
    rows = []
    for uid, u in users.items():
        ss = [s for s in sess.get(uid, []) if s.ended <= end and (not ch.scenario_id or s.scenario_id == ch.scenario_id)
              and (not ch.category or s.category == ch.category)]
        if ch.metric == "sessions":
            v: Optional[float] = len(ss)
        elif ch.metric == "xp":
            v = sum(session_xp(s.score) for s in ss)
        elif ch.metric == "best_score":
            v = max((s.score for s in ss), default=None)
        else:
            v = round(sum(s.score for s in ss) / len(ss), 1) if ss else None
        rows.append({"user_id": uid, "name": u.name, "team": u.team, "value": v, "sessions": len(ss),
                     "reached": ch.target is not None and v is not None and v >= ch.target})
    rows.sort(key=lambda r: (r["value"] is None, -(r["value"] or 0), -r["sessions"], r["name"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1 if r["value"] not in (None, 0) else None
    return rows


def challenge_wins(db: Session, user_id: str) -> int:
    """Ended challenges (with at least two people taking part) that this learner finished first in."""
    now = utcnow()
    ids = db.exec(select(ChallengeEntry.challenge_id).where(ChallengeEntry.user_id == user_id)).all()
    wins = 0
    for ch in db.exec(select(Challenge).where(Challenge.id.in_(list(ids)))).all() if ids else []:
        if aware(ch.ends_at) > now:
            continue
        rows = [r for r in standings(db, ch) if r["rank"]]
        if len(rows) >= 2 and rows[0]["user_id"] == user_id and rows[0]["value"] != rows[1]["value"]:
            wins += 1
    return wins


def team_overview(db: Session, users: list[User]) -> list[dict[str, Any]]:
    """Manager view: who is building the habit and who has gone quiet. Not limited by leaderboard opt-in, since
    managers already see their team's sessions."""
    sess = completed(db, [u.id for u in users])
    bdg = badges_of(db, [u.id for u in users])
    today = datetime.now(tz()).date()
    out = []
    for u in users:
        ss = sess.get(u.id, [])
        cur, longest = streaks({s.day for s in ss}, today)
        wk = [s for s in ss if week_start(s.day) == week_start(today)]
        out.append({"user_id": u.id, "name": u.name, "team": u.team, "streak": cur, "longest_streak": longest,
                    "goal": u.weekly_goal, "week_sessions": len(wk), "goal_met": len(wk) >= max(1, u.weekly_goal),
                    "badges": len(bdg.get(u.id, [])), "last_active": ss[-1].ended.isoformat() if ss else None,
                    "days_inactive": (today - ss[-1].day).days if ss else None})
    out.sort(key=lambda r: (r["days_inactive"] is not None, -(r["days_inactive"] or 0)))  # quietest first
    return out

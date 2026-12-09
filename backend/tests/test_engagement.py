"""Engagement: streaks, weekly goals, badges, opt-in leaderboards, challenges."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db import engine
from app.main import app
from app.models import RoleplaySession
from app.services import engagement as eng

LINES = ["Hi, I'm calling because teams like yours lose deals to missed follow-ups. Have you seen that?",
         "What happens today when a lead comes in?", "Would a 20 minute demo on Thursday work?"]


def login(c, email, pw):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def register(c, email, name, team="Gamers"):
    r = c.post("/api/v1/auth/register", json={"email": email, "name": name, "password": "secret123", "team": team})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}, r.json()["data"]["user"]["id"]


def play(c, h, sid):
    r = c.post("/api/v1/sessions", headers=h, json={"scenario_id": sid, "consent_transcript": True, "twist": False})
    sess = r.json()["data"]["session"]["id"]
    for m in LINES:
        c.post(f"/api/v1/sessions/{sess}/turn", headers=h, json={"text": m, "voice": False})
    return c.post(f"/api/v1/sessions/{sess}/end", headers=h).json()["data"]


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def test_streaks_goal_weeks_and_levels():
    today = date(2026, 12, 9)  # a Wednesday
    days = {today, today - timedelta(1), today - timedelta(2), today - timedelta(10), today - timedelta(11)}
    assert eng.streaks(days, today) == (3, 3)
    assert eng.streaks(days - {today}, today) == (2, 2)  # yesterday still counts until today ends
    assert eng.streaks(days - {today, today - timedelta(1)}, today) == (0, 2)
    mk = lambda d: eng.Done("s", "x", "sales", "en-IN", 80, datetime.now(timezone.utc), d, False, 5)  # noqa: E731
    sess = [mk(today), mk(today - timedelta(7)), mk(today - timedelta(8)), mk(today - timedelta(14))]
    assert eng.goal_weeks(sess, 2, today) == 1  # this week not met yet -> count from last week
    assert eng.goal_weeks(sess, 1, today) == 3
    assert eng.level(0) == {"level": 1, "xp_into": 0, "xp_needed": 100}
    assert eng.level(100)["level"] == 2 and eng.level(299)["level"] == 2 and eng.level(300)["level"] == 3
    assert eng.session_xp(85) == 10 + 9 + 5 and eng.session_xp(40) == 14


def test_badges_goals_and_streak_from_sessions(c):
    h, uid = register(c, "streaky@aalai.local", "Streaky Sam")
    sid = c.get("/api/v1/scenarios", headers=h).json()["data"][0]["id"]
    me = c.get("/api/v1/engagement/me", headers=h).json()["data"]
    assert me["sessions"] == 0 and me["streak"] == 0 and me["badge_count"] == 0 and me["level"]["level"] == 1
    out = play(c, h, sid)
    assert "first_session" in {b["key"] for b in out["new_badges"]}
    # spread three more sessions over the previous days to build a streak
    for back in (1, 2, 3):
        play(c, h, sid)
    with Session(engine) as db:
        rows = db.exec(select(RoleplaySession).where(RoleplaySession.user_id == uid).order_by(RoleplaySession.started_at)).all()
        for back, rs in zip((3, 2, 1), rows[1:]):
            rs.ended_at = datetime.now(timezone.utc) - timedelta(days=back)
            rs.started_at = rs.ended_at - timedelta(minutes=5)
            db.add(rs)
        db.commit()
    c.patch("/api/v1/engagement/me", headers=h, json={"weekly_goal": 1})
    me = c.get("/api/v1/engagement/me", headers=h).json()["data"]
    assert me["streak"] == 4 and me["longest_streak"] == 4 and me["practised_today"]
    assert me["goal"] == 1 and me["goal_met"]
    earned = {b["key"] for b in me["badges"] if b["earned"]}
    assert {"first_session", "streak_3", "goal_met"} <= earned and "streak_7" not in earned
    assert me["xp"] >= 4 * 10 + 3 * eng.BADGE_XP
    notes = c.get("/api/v1/notifications", headers=h).json()["data"]
    assert any(n["kind"] == "badge" for n in (notes["items"] if isinstance(notes, dict) else notes))
    assert c.patch("/api/v1/engagement/me", headers=h, json={"weekly_goal": 0}).status_code == 422


def test_leaderboard_is_opt_in(c):
    a, _ = register(c, "lb-a@aalai.local", "Asha Board", team="Board")
    b, _ = register(c, "lb-b@aalai.local", "Bilal Board", team="Board")
    sid = c.get("/api/v1/scenarios", headers=a).json()["data"][0]["id"]
    play(c, a, sid)
    play(c, b, sid)
    lb = c.get("/api/v1/engagement/leaderboard?period=week&scope=team", headers=a).json()["data"]
    assert lb["rows"] == [] and lb["opted_in"] is False
    c.patch("/api/v1/engagement/me", headers=a, json={"leaderboard_opt_in": True})
    lb = c.get("/api/v1/engagement/leaderboard?period=week&scope=team", headers=b).json()["data"]
    assert [r["name"] for r in lb["rows"]] == ["Asha Board"]  # Bilal has not opted in, so he is not listed
    assert lb["me"] is None
    c.patch("/api/v1/engagement/me", headers=b, json={"leaderboard_opt_in": True})
    lb = c.get("/api/v1/engagement/leaderboard?period=all&scope=team", headers=b).json()["data"]
    assert {r["name"] for r in lb["rows"]} == {"Asha Board", "Bilal Board"} and lb["me"]["is_me"]
    assert [r["rank"] for r in lb["rows"]] == [1, 2] and lb["rows"][0]["xp"] >= lb["rows"][1]["xp"]
    assert c.get("/api/v1/engagement/leaderboard?period=year", headers=b).status_code == 422


def test_challenges(c):
    M = login(c, "manager@aalai.local", "manager123")
    A = login(c, "admin@aalai.local", "admin123")
    x, _ = register(c, "ch-x@aalai.local", "Xena Challenger", team="Arena")
    y, _ = register(c, "ch-y@aalai.local", "Yusuf Challenger", team="Arena")
    sid = c.get("/api/v1/scenarios", headers=x).json()["data"][0]["id"]
    assert c.post("/api/v1/engagement/challenges", headers=x, json={"title": "Nope", "ends_at": "2030-01-01T00:00:00Z"}).status_code == 403
    end = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    bad = c.post("/api/v1/engagement/challenges", headers=A, json={"title": "Too long", "ends_at": "2035-01-01T00:00:00Z"})
    assert bad.status_code == 400
    r = c.post("/api/v1/engagement/challenges", headers=A,
               json={"title": "Arena sprint", "metric": "sessions", "target": 2, "team": "Arena", "ends_at": end})
    assert r.status_code == 200, r.text
    ch = r.json()["data"]
    assert ch["status"] == "live" and ch["participants"] == 0 and ch["team"] == "Arena"
    # the sales manager's team can't see the Arena challenge
    assert c.get(f"/api/v1/engagement/challenges/{ch['id']}", headers=M).status_code == 404
    assert ch["id"] in {x_["id"] for x_ in c.get("/api/v1/engagement/challenges", headers=y).json()["data"]}
    play(c, x, sid)  # before joining: still counts, the window is what matters
    c.post(f"/api/v1/engagement/challenges/{ch['id']}/join", headers=x)
    c.post(f"/api/v1/engagement/challenges/{ch['id']}/join", headers=y)
    play(c, x, sid)
    play(c, y, sid)
    d = c.get(f"/api/v1/engagement/challenges/{ch['id']}", headers=y).json()["data"]
    st = {r["name"]: r for r in d["standings"]}
    assert st["Xena Challenger"]["value"] == 2 and st["Xena Challenger"]["reached"] and st["Xena Challenger"]["rank"] == 1
    assert st["Yusuf Challenger"]["value"] == 1 and not st["Yusuf Challenger"]["reached"]
    assert d["joined"] and d["leader"]["name"] == "Xena Challenger"
    # once it ends, the winner gets the Champion badge
    with Session(engine) as db:
        from app.models import Challenge
        row = db.get(Challenge, ch["id"])
        row.ends_at = datetime.now(timezone.utc) - timedelta(microseconds=1)
        db.add(row)
        db.commit()
    me = c.get("/api/v1/engagement/me", headers=x).json()["data"]
    assert "challenge_win" in {b["key"] for b in me["badges"] if b["earned"]}
    assert c.post(f"/api/v1/engagement/challenges/{ch['id']}/join", headers=y).status_code == 400
    c.post(f"/api/v1/engagement/challenges/{ch['id']}/leave", headers=y)
    assert c.delete(f"/api/v1/engagement/challenges/{ch['id']}", headers=M).status_code == 404
    assert c.delete(f"/api/v1/engagement/challenges/{ch['id']}", headers=A).status_code == 200


def test_manager_team_overview(c):
    M = login(c, "manager@aalai.local", "manager123")
    L = login(c, "learner@aalai.local", "learner123")
    assert c.get("/api/v1/engagement/team", headers=L).status_code == 403
    rows = c.get("/api/v1/engagement/team", headers=M).json()["data"]
    assert rows and all(r["team"] == "Sales" for r in rows)
    assert {"streak", "week_sessions", "goal", "badges", "days_inactive"} <= set(rows[0])

"""Data retention: policy validation, scheduled purge with legal hold, scores-only mode, export and erasure."""
import io
import json
import zipfile
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db import engine
from app.main import app
from app.models import AuditEvent, RoleplaySession, Turn, User, utcnow


def login(c, email, pw):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def A(c):
    return login(c, "admin@aalai.local", "admin123")


@pytest.fixture(autouse=True)
def reset_policy(c, A):
    yield
    assert c.put("/api/v1/privacy/policy", headers=A, json={}).status_code == 200  # back to "keep everything"


def new_learner(c, tag):
    email = f"ret-{tag}-{utcnow().timestamp()}@example.com"
    r = c.post("/api/v1/auth/register", json={"email": email, "password": "secret123", "name": f"Ret {tag}"})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    return {"Authorization": f"Bearer {d['token']}"}, d["user"]["id"], email


def play(c, h):
    sid = c.get("/api/v1/scenarios", headers=h).json()["data"][0]["id"]
    sess = c.post("/api/v1/sessions", headers=h, json={"scenario_id": sid, "consent_transcript": True}).json()["data"]["session"]["id"]
    for m in ("Hello, thanks for your time today.", "What matters most to you in a solution like this?"):
        assert c.post(f"/api/v1/sessions/{sess}/turn", headers=h, json={"text": m, "voice": False}).status_code == 200
    return sess, c.post(f"/api/v1/sessions/{sess}/end", headers=h).json()["data"]


def backdate(sess, days):
    with Session(engine) as db:
        rs = db.get(RoleplaySession, sess)
        rs.started_at = utcnow() - timedelta(days=days, minutes=30)
        rs.ended_at = utcnow() - timedelta(days=days)
        db.add(rs)
        db.commit()


def test_policy_is_admin_only_and_validated(c, A):
    L, _, _ = new_learner(c, "pol")
    assert c.get("/api/v1/privacy/policy", headers=L).status_code == 403
    assert c.put("/api/v1/privacy/policy", headers=A, json={"audit_days": 30}).status_code == 400
    assert c.put("/api/v1/privacy/policy", headers=A, json={"transcript_days": 90, "session_delete_days": 30}).status_code == 400
    assert c.put("/api/v1/privacy/policy", headers=A, json={"storage_mode": "nothing"}).status_code == 400
    r = c.put("/api/v1/privacy/policy", headers=A, json={"transcript_days": 30, "audit_days": 400})
    assert r.status_code == 200 and r.json()["data"]["policy"]["transcript_days"] == 30
    # learners can read what is kept about them
    assert c.get("/api/v1/privacy/me", headers=L).json()["data"]["policy"]["transcript_days"] == 30


def test_purge_removes_old_transcripts_but_keeps_scores_and_honours_legal_hold(c, A):
    L, uid, _ = new_learner(c, "purge")
    old, report = play(c, L)
    held, _ = play(c, L)
    recent, _ = play(c, L)
    score = report["overall_score"]
    assert any(cr.get("evidence") for cr in report["evaluation"]["criteria"])
    backdate(old, 40)
    backdate(held, 40)
    assert c.put(f"/api/v1/privacy/sessions/{held}/hold", headers=A, json={"hold": True}).status_code == 400  # reason required
    assert c.put(f"/api/v1/privacy/sessions/{held}/hold", headers=A, json={"hold": True, "reason": "Case 42"}).status_code == 200
    assert c.delete(f"/api/v1/sessions/{held}", headers=L).status_code == 409  # held: learner cannot delete either
    c.put("/api/v1/privacy/policy", headers=A, json={"transcript_days": 30})

    preview = c.post("/api/v1/privacy/purge", headers=A).json()["data"]
    assert preview["dry_run"] and preview["counts"]["session_transcripts"] >= 1 and preview["counts"]["skipped_legal_hold"] >= 1
    assert c.get(f"/api/v1/sessions/{old}", headers=L).json()["data"]["turns"]  # dry run changed nothing

    run = c.post("/api/v1/privacy/purge?dry_run=false", headers=A).json()["data"]
    assert not run["dry_run"] and run["audit_ref"]
    d = c.get(f"/api/v1/sessions/{old}", headers=L).json()["data"]
    assert d["turns"] == [] and d["transcript_purged_at"]
    assert d["overall_score"] == score  # the score survives
    assert all(not cr.get("evidence") for cr in d["evaluation"]["criteria"])  # quotes are scrubbed
    assert all(not m.get("quote") for m in d["evaluation"].get("key_moments", []))
    assert all(not b.get("original") for b in d["evaluation"].get("better_responses", []))
    assert c.get(f"/api/v1/sessions/{held}", headers=L).json()["data"]["turns"]  # legal hold
    assert c.get(f"/api/v1/sessions/{recent}", headers=L).json()["data"]["turns"]  # not old enough
    assert c.get("/api/v1/privacy/policy", headers=A).json()["data"]["last_run"]["by"]
    c.put(f"/api/v1/privacy/sessions/{held}/hold", headers=A, json={"hold": False})


def test_scores_only_mode_drops_transcript_after_scoring(c, A):
    c.put("/api/v1/privacy/policy", headers=A, json={"storage_mode": "scores_only"})
    L, _, _ = new_learner(c, "scores")
    sess, report = play(c, L)
    assert report["transcript_retained"] is False and report["turns"]  # shown once in the report response
    d = c.get(f"/api/v1/sessions/{sess}", headers=L).json()["data"]
    assert d["turns"] == [] and d["overall_score"] is not None
    with Session(engine) as db:
        assert not db.exec(select(Turn).where(Turn.session_id == sess)).all()


def test_export_contains_everything(c, A):
    L, uid, email = new_learner(c, "export")
    sess, _ = play(c, L)
    r = c.get("/api/v1/privacy/me/export", headers=L)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert {"README.txt", "profile.json", "sessions.json", "calls.json", "audit.json"} <= set(z.namelist())
    profile = json.loads(z.read("profile.json"))
    assert profile["email"] == email and "password_hash" not in profile
    sessions = json.loads(z.read("sessions.json"))["sessions"]
    assert sessions[0]["id"] == sess and sessions[0]["transcript"] and sessions[0]["evaluation"]["overall_score"] is not None
    assert c.get(f"/api/v1/privacy/users/{uid}/export", headers=A).status_code == 200
    assert c.get(f"/api/v1/privacy/users/{uid}/export", headers=L).status_code == 403
    with Session(engine) as db:
        assert db.exec(select(AuditEvent).where(AuditEvent.event_type == "DATA_EXPORTED", AuditEvent.target == uid)).all()


def test_erasure_request_and_erasure(c, A):
    L, uid, email = new_learner(c, "erase")
    sess, _ = play(c, L)
    r = c.post("/api/v1/privacy/me/erasure-request", headers=L, json={"reason": "Leaving the company"})
    assert r.json()["data"]["admins_notified"] >= 1
    assert any(n["kind"] == "erasure_request" for n in c.get("/api/v1/notifications", headers=A).json()["data"]["items"])

    assert c.post(f"/api/v1/privacy/users/{uid}/erase", headers=A, json={"confirm_email": "wrong@x"}).status_code == 400
    c.put(f"/api/v1/privacy/users/{uid}/hold", headers=A, json={"hold": True, "reason": "Dispute"})
    assert c.post(f"/api/v1/privacy/users/{uid}/erase", headers=A, json={"confirm_email": email}).status_code == 409
    c.put(f"/api/v1/privacy/users/{uid}/hold", headers=A, json={"hold": False})

    r = c.post(f"/api/v1/privacy/users/{uid}/erase", headers=A, json={"confirm_email": email.upper()})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["counts"]["sessions"] == 1
    assert c.get("/api/v1/auth/me", headers=L).status_code == 401  # token no longer works
    assert c.post("/api/v1/auth/login", json={"email": email, "password": "secret123"}).status_code == 401
    with Session(engine) as db:
        u = db.get(User, uid)
        assert u.name == "Deleted user" and u.email.endswith("@invalid") and u.erased_at
        assert db.get(RoleplaySession, sess) is None
        events = db.exec(select(AuditEvent).where((AuditEvent.actor == uid) | (AuditEvent.target == uid))).all()
        assert events and all(email not in e.detail and "Ret erase" not in e.detail for e in events)
    rows = c.get("/api/v1/privacy/users?q=deleted", headers=A).json()["data"]
    assert any(x["id"] == uid and x["erased_at"] for x in rows)
    assert c.post(f"/api/v1/privacy/users/{uid}/erase", headers=A, json={"confirm_email": "x"}).status_code == 409


def test_admin_cannot_erase_self(c, A):
    me = c.get("/api/v1/auth/me", headers=A).json()["data"]
    r = c.post(f"/api/v1/privacy/users/{me['id']}/erase", headers=A, json={"confirm_email": me["email"]})
    assert r.status_code == 409

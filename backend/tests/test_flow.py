"""End-to-end API test in mock mode (no OpenAI / Sarvam keys needed)."""
import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["OPENAI_API_KEY"] = ""
os.environ["SARVAM_API_KEY"] = ""
os.environ["SEED_DEMO"] = "true"
os.environ["AALAI_SECRET_KEY"] = "test-secret-key-that-is-long-enough-32b"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def login(c, email, pw):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def test_full_roleplay_flow():
    with TestClient(app) as c:
        L = login(c, "learner@aalai.local", "learner123")
        M = login(c, "manager@aalai.local", "manager123")

        scen = c.get("/api/v1/scenarios", headers=L).json()["data"]
        assert len(scen) >= 8
        sid = scen[0]["id"]

        # learners cannot create scenarios
        assert c.post("/api/v1/scenarios/generate", headers=L, json={"brief": "a test brief"}).status_code == 403

        # manager assigns
        users = c.get("/api/v1/auth/users", headers=M).json()["data"]
        rohan = next(u for u in users if u["email"] == "learner@aalai.local")
        asg = c.post("/api/v1/assignments", headers=M, json={"scenario_id": sid, "learner_ids": [rohan["id"]], "min_score": 10}).json()["data"][0]

        # consent required
        r = c.post("/api/v1/sessions", headers=L, json={"scenario_id": sid})
        assert r.status_code == 400 and r.json()["code"] == "CONSENT_REQUIRED"

        r = c.post("/api/v1/sessions", headers=L, json={"scenario_id": sid, "consent_transcript": True, "assignment_id": asg["id"]})
        assert r.status_code == 200, r.text
        body = r.json()
        sess = body["data"]["session"]["id"]
        assert body["data"]["opening"] and body["data"]["tts"] == "browser"
        assert body["audit_ref"].startswith("aud_")

        for msg in ["Hi Priya, I'm calling because many D2C founders lose deals to missed follow-ups. Is that something you've seen?",
                    "What happens today when a wholesale lead comes in?",
                    "Um, basically, would a 20 minute demo on Thursday work?"]:
            r = c.post(f"/api/v1/sessions/{sess}/turn", headers=L, json={"text": msg, "audio_ms": 6000})
            assert r.status_code == 200, r.text
            assert r.json()["data"]["reply"]

        assert c.post(f"/api/v1/sessions/{sess}/hint", headers=L).json()["data"]["tip"]

        # audio turn without Sarvam -> 503 with clear code
        r = c.post(f"/api/v1/sessions/{sess}/turn/audio", headers=L, files={"audio": ("t.webm", b"123", "audio/webm")})
        assert r.status_code == 503 and r.json()["code"] == "STT_UNAVAILABLE"

        # another learner cannot read the session
        K = login(c, "kavya@aalai.local", "learner123")
        assert c.get(f"/api/v1/sessions/{sess}", headers=K).status_code == 403

        rep = c.post(f"/api/v1/sessions/{sess}/end", headers=L).json()["data"]
        assert rep["status"] == "COMPLETED" and rep["overall_score"] is not None
        assert rep["metrics"]["questions_asked"] == 3 and rep["metrics"]["filler_count"] >= 2
        assert len(rep["evaluation"]["criteria"]) == 5

        # manager can view team member report; assignment updated
        assert c.get(f"/api/v1/sessions/{sess}", headers=M).status_code == 200
        a = c.get("/api/v1/assignments", headers=L).json()["data"][0]
        assert a["status"] in ("PASSED", "ATTEMPTED")

        me = c.get("/api/v1/analytics/me", headers=L).json()["data"]
        assert me["sessions"] == 1 and me["skills"]
        team = c.get("/api/v1/analytics/team", headers=M).json()["data"]
        assert team["leaderboard"][0]["name"] == "Rohan Learner"

        gen = c.post("/api/v1/scenarios/generate", headers=M, json={"brief": "Pitch solar panels to a farmer", "language": "mr-IN", "save": True})
        assert gen.status_code == 200 and gen.json()["data"]["is_published"] is False

        assert c.delete(f"/api/v1/sessions/{sess}", headers=L).status_code == 200

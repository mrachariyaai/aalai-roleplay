"""End-to-end API test in mock mode (no OpenAI / Sarvam keys needed)."""
from fastapi.testclient import TestClient

from app.main import app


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
        assert "Rohan Learner" in [r["name"] for r in team["leaderboard"]]

        gen = c.post("/api/v1/scenarios/generate", headers=M, json={"brief": "Pitch solar panels to a farmer", "language": "mr-IN", "save": True})
        assert gen.status_code == 200 and gen.json()["data"]["is_published"] is False

        assert c.delete(f"/api/v1/sessions/{sess}", headers=L).status_code == 200


def test_scoring_v2_report_focus_and_comparison():
    with TestClient(app) as c:
        L = login(c, "kavya@aalai.local", "learner123")
        sid = c.get("/api/v1/scenarios", headers=L).json()["data"][1]["id"]
        assert c.post("/api/v1/sessions", headers=L, json={"scenario_id": sid, "consent_transcript": True, "focus": "nope"}).status_code == 400
        scores = []
        for attempt in range(2):
            s = c.post("/api/v1/sessions", headers=L, json={"scenario_id": sid, "consent_transcript": True,
                                                            "focus": "listening", "code_mix": True}).json()["data"]["session"]
            assert s["focus"] == "listening" and s["code_mix"] is True
            for msg in ["I'm so sorry, that sounds really frustrating.", "Can you share the order number?", "I will personally track it today."]:
                c.post(f"/api/v1/sessions/{s['id']}/turn", headers=L, json={"text": msg})
            rep = c.post(f"/api/v1/sessions/{s['id']}/end", headers=L).json()["data"]
            ev = rep["evaluation"]
            sc = ev["scoring"]
            assert sc["version"] == 2 and set(sc["breakdown"]) == {"content", "delivery", "outcome"}
            assert rep["overall_score"] == sc["overall"] == ev["overall_score"] and sc["level"]
            assert ev["delivery"]["components"] and ev["competencies"] and ev["improvement_plan"]
            assert all({"technique", "drill", "practice"} <= set(p) for p in ev["improvement_plan"])
            scores.append(sc["overall"])
        assert ev["comparison"]["previous_score"] == scores[0]
        me = c.get("/api/v1/analytics/me", headers=L).json()["data"]
        assert me["competencies"] and me["level"] and isinstance(me["development_plan"], list)
        fw = c.get("/api/v1/analytics/framework", headers=L).json()["data"]
        assert len(fw["competencies"]) == 8 and fw["weights"]["content"] == 0.6
        M = login(c, "manager@aalai.local", "manager123")
        team = c.get("/api/v1/analytics/team", headers=M).json()["data"]
        assert team["heatmap"] and team["competency_gaps"]


def test_ui_translation_and_language_setting():
    with TestClient(app) as c:
        L = login(c, "learner@aalai.local", "learner123")
        assert c.patch("/api/v1/auth/me", headers=L, json={"preferred_language": "xx-IN"}).status_code == 400
        assert c.patch("/api/v1/auth/me", headers=L, json={"preferred_language": "ta-IN"}).json()["data"]["preferred_language"] == "ta-IN"
        r = c.post("/api/v1/i18n/translate", headers=L, json={"language": "ta-IN", "strings": ["Practice Library", "Practice Library"]})
        assert r.json()["data"]["strings"] == {"Practice Library": "Practice Library"}  # demo mode: falls back to English
        assert c.post("/api/v1/i18n/translate", headers=L, json={"language": "zz", "strings": ["x"]}).status_code == 400
        assert c.post("/api/v1/i18n/translate", headers=L, json={"language": "hi-IN", "strings": ["x" * 500]}).status_code == 413
        assert c.post("/api/v1/i18n/translate", json={"language": "hi-IN", "strings": ["x"]}).status_code == 401
        c.patch("/api/v1/auth/me", headers=L, json={"preferred_language": "en-IN"})

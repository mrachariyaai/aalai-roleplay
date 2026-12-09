"""Manager review & coaching, learning paths, real-call analysis."""
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import calls as calls_svc

LINES = ["Hi, I'm calling because teams like yours lose deals to missed follow-ups. Have you seen that?",
         "What happens today when a lead comes in?", "Would a 20 minute demo on Thursday work?"]


def login(c, email, pw):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def who(c):
    return {"L": login(c, "kavya@aalai.local", "learner123"), "M": login(c, "manager@aalai.local", "manager123"),
            "A": login(c, "admin@aalai.local", "admin123"), "R": login(c, "learner@aalai.local", "learner123")}


def play(c, h, sid):
    r = c.post("/api/v1/sessions", headers=h, json={"scenario_id": sid, "consent_transcript": True})
    assert r.status_code == 200, r.text
    sess = r.json()["data"]["session"]["id"]
    for m in LINES:
        c.post(f"/api/v1/sessions/{sess}/turn", headers=h, json={"text": m, "voice": False})
    return c.post(f"/api/v1/sessions/{sess}/end", headers=h).json()["data"]


def scenarios(c, h):
    return [s["id"] for s in c.get("/api/v1/scenarios", headers=h).json()["data"]]


def test_review_comments_and_score_adjustment(c, who):
    L, M, R = who["L"], who["M"], who["R"]
    sid = scenarios(c, L)[1]
    rep = play(c, L, sid)
    sess, ai = rep["id"], rep["overall_score"]
    turn = next(t for t in rep["turns"] if t["speaker"] == "learner")

    # pending in the manager's queue
    q = c.get("/api/v1/reviews", headers=M).json()["data"]
    assert any(x["session_id"] == sess for x in q)
    # learners can't use the queue or review
    assert c.get("/api/v1/reviews", headers=L).status_code == 403
    assert c.put(f"/api/v1/sessions/{sess}/review", headers=L, json={"summary": "me"}).status_code == 403
    # another learner can't comment
    assert c.post(f"/api/v1/sessions/{sess}/comments", headers=R, json={"body": "hi"}).status_code == 403

    r = c.post(f"/api/v1/sessions/{sess}/comments", headers=M, json={"body": "Great open question", "turn_id": turn["id"], "kind": "praise"})
    assert r.status_code == 200, r.text
    cid = r.json()["data"]["id"]
    assert c.post(f"/api/v1/sessions/{sess}/comments", headers=M, json={"body": "x", "turn_id": 999999}).status_code == 400
    n = c.get("/api/v1/notifications", headers=L).json()["data"]
    assert n["unread"] >= 1 and n["items"][0]["link"] == f"/report/{sess}"
    # learner replies -> manager notified
    c.post(f"/api/v1/sessions/{sess}/comments", headers=L, json={"body": "Thanks!"})
    assert any("replied" in i["title"] for i in c.get("/api/v1/notifications", headers=M).json()["data"]["items"])
    # only the author deletes
    assert c.delete(f"/api/v1/sessions/{sess}/comments/{cid}", headers=L).status_code == 403

    # adjusting needs a reason
    r = c.put(f"/api/v1/sessions/{sess}/review", headers=M, json={"adjusted_score": 95})
    assert r.status_code == 400 and r.json()["code"] == "REASON_REQUIRED"
    r = c.put(f"/api/v1/sessions/{sess}/review", headers=M,
              json={"adjusted_score": 95, "reason": "AI missed the strong close", "summary": "Well done"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["overall_score"] == 95
    assert any(e["type"] == "certificate" for e in r.json()["data"]["events"])
    got = c.get(f"/api/v1/sessions/{sess}", headers=L).json()["data"]
    assert got["overall_score"] == 95 and got["evaluation"]["review"]["ai_score"] == ai
    assert got["evaluation"]["scoring"]["passed"] is True and got["certificate"]["status"] == "valid"
    rv = c.get(f"/api/v1/sessions/{sess}/review", headers=L).json()["data"]
    assert rv["review"]["adjusted_score"] == 95 and rv["review"]["ai_score"] == ai and len(rv["comments"]) == 2
    assert not rv["can_review"]
    assert not any(x["session_id"] == sess for x in c.get("/api/v1/reviews", headers=M).json()["data"])

    # lowering below the pass mark revokes the certificate it earned
    r = c.put(f"/api/v1/sessions/{sess}/review", headers=M, json={"adjusted_score": 20, "reason": "Misleading claim"})
    assert r.json()["data"]["overall_score"] == 20
    got = c.get(f"/api/v1/sessions/{sess}", headers=L).json()["data"]
    assert got["certificate"]["status"] == "revoked"
    # back to the AI score: no reason needed, certificate state follows the score
    r = c.put(f"/api/v1/sessions/{sess}/review", headers=M, json={"adjusted_score": None, "summary": "ok"})
    assert r.json()["data"]["overall_score"] == ai

    # mark all read
    c.post("/api/v1/notifications/read-all", headers=L)
    assert c.get("/api/v1/notifications", headers=L).json()["data"]["unread"] == 0


def test_learning_path(c, who):
    L, M = who["L"], who["M"]
    ids = scenarios(c, M)[3:6]
    assert c.post("/api/v1/paths", headers=L, json={"title": "x", "steps": [{"scenario_id": ids[0]}]}).status_code == 403
    r = c.post("/api/v1/paths", headers=M, json={"title": "Objection mastery", "pass_mark": 1,
                                                 "steps": [{"scenario_id": i} for i in ids]})
    assert r.status_code == 200, r.text
    pid = r.json()["data"]["id"]
    assert c.post("/api/v1/paths", headers=M, json={"title": "dup", "steps": [{"scenario_id": ids[0]}, {"scenario_id": ids[0]}]}).status_code == 400

    users = c.get("/api/v1/auth/users", headers=M).json()["data"]
    kavya = next(u for u in users if u["email"] == "kavya@aalai.local")
    assert c.post(f"/api/v1/paths/{pid}/assign", headers=M, json={"learner_ids": [kavya["id"]]}).status_code == 200
    p = c.get(f"/api/v1/paths/{pid}", headers=L).json()["data"]
    assert p["enrollment"]["status"] == "IN_PROGRESS"
    assert [s["state"] for s in p["progress"]["steps"]] == ["current", "locked", "locked"]

    # pass step 2 out of order: shows passed but does not unlock step 3
    rep = play(c, L, ids[1])
    p = c.get(f"/api/v1/paths/{pid}", headers=L).json()["data"]
    assert [s["state"] for s in p["progress"]["steps"]] == ["current", "passed", "locked"] and p["progress"]["passed"] == 0

    rep = play(c, L, ids[0])
    assert rep["path_updates"] and rep["path_updates"][0]["event"] == "step"
    p = c.get(f"/api/v1/paths/{pid}", headers=L).json()["data"]
    assert [s["state"] for s in p["progress"]["steps"]] == ["passed", "passed", "current"]

    rep = play(c, L, ids[2])
    up = rep["path_updates"][0]
    assert up["event"] == "completed" and up["certificate"]["action"] == "issued"
    certs = c.get("/api/v1/certificates", headers=L).json()["data"]
    pc = next(x for x in certs if x["kind"] == "path")
    assert pc["scenario_title"] == "Objection mastery" and pc["path_id"] == pid
    v = c.get(f"/api/v1/certificates/verify/{pc['code']}").json()["data"]
    assert v["kind"] == "path" and v["scenario_title"] == "Objection mastery"
    assert c.get(f"/api/v1/certificates/{pc['id']}/pdf", headers=L).status_code == 200

    tp = c.get(f"/api/v1/paths/{pid}/progress", headers=M).json()["data"]
    row = next(x for x in tp if x["learner"]["id"] == kavya["id"])
    assert row["status"] == "COMPLETED" and row["percent"] == 100
    kinds = [n["kind"] for n in c.get("/api/v1/notifications", headers=L).json()["data"]["items"]]
    assert {"path_assigned", "path_step", "path_completed"} <= set(kinds)


def test_redaction_and_parsing():
    t, n = calls_svc.redact("Call me on +91 98765 43210 or 9876543210, mail a.b@corp.in, card 4111 1111 1111 1111, PAN ABCDE1234F, upi ravi@okicici")
    assert "98765" not in t and "a.b@corp.in" not in t and "4111" not in t and "ABCDE1234F" not in t and "ravi@okicici" not in t
    assert n >= 6
    vtt = "WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\n<v Asha Rao>Hello, thanks for taking my call.</v>\n\n2\n00:00:04.500 --> 00:00:06.000\n<v Vikram>Sure, but I only have five minutes.</v>\n\n3\n00:00:06.000 --> 00:00:07.000\n<v Vikram>What is this about?</v>\n"
    p = calls_svc.parse_transcript(vtt)
    assert p.speakers == ["Asha Rao", "Vikram"] and len(p.turns) == 2 and p.turns[1][1].endswith("What is this about?")
    zoom = "[00:00:01] Agent: Good morning!\n[00:00:03] Customer: Hi, the price is too high.\n00:10 Agent: I understand."
    assert [s for s, _ in calls_svc.parse_transcript(zoom).turns] == ["Agent", "Customer", "Agent"]
    otter = "Priya Sharma  0:01\nHello there.\nRahul  0:04\nNot interested, sorry.\n"
    assert calls_svc.parse_transcript(otter).turns == [("Priya Sharma", "Hello there."), ("Rahul", "Not interested, sorry.")]


def test_real_call_analysis(c, who):
    L, M, R = who["L"], who["M"], who["R"]
    transcript = ("Rep: Hi Mr Shah, this is Kavya from Acme. Is now a good time?\n"
                  "Customer: Okay, but I'm busy. My number is 9876543210 if we get cut off.\n"
                  "Rep: What made you look at CRM tools this quarter?\n"
                  "Customer: Honestly it seems expensive compared to Excel. Why should I pay?\n"
                  "Rep: I understand. What does a lost lead cost you today?\n"
                  "Customer: But I'm not sure my team will use it?\n"
                  "Rep: Could we do a 20 minute demo with your team on Thursday?\n"
                  "Customer: Fine, send me an invite.\n")
    form = {"title": "Shah Traders discovery", "category": "sales", "language": "en-IN", "text": transcript}
    assert c.post("/api/v1/calls", headers=L, data=form).json()["code"] == "CONSENT_REQUIRED"
    sp = c.post("/api/v1/calls/speakers", headers=L, data={"text": transcript}).json()["data"]
    assert [s["label"] for s in sp["speakers"]] == ["Rep", "Customer"]
    r = c.post("/api/v1/calls", headers=L, data={**form, "consent": "true", "my_speaker": "Rep"})
    assert r.status_code == 200, r.text
    cid = r.json()["data"]["id"]
    for _ in range(50):
        got = c.get(f"/api/v1/calls/{cid}", headers=L).json()["data"]
        if got["status"] != "PROCESSING":
            break
        time.sleep(0.1)
    assert got["status"] == "READY", got["error"]
    assert got["overall_score"] is not None and got["redacted"] >= 1
    assert all("9876543210" not in t["text"] for t in got["turns"])
    assert got["turns"][0]["speaker"] == "learner" and got["turns"][1]["speaker"] == "persona"
    ev = got["evaluation"]
    assert ev["criteria"] and ev["insights"]["objections"] and ev["improvement_plan"] is not None

    # manager of the team can view, other learners can't
    assert c.get(f"/api/v1/calls/{cid}", headers=M).status_code == 200
    assert c.get(f"/api/v1/calls/{cid}", headers=R).status_code == 404
    assert any(x["id"] == cid for x in c.get("/api/v1/calls?scope=team", headers=M).json()["data"])

    # recordings need Sarvam
    r = c.post("/api/v1/calls", headers=L, data={**form, "consent": "true", "text": ""},
               files={"file": ("call.mp3", b"ID3fake", "audio/mpeg")})
    assert r.status_code == 503 and r.json()["code"] == "STT_UNAVAILABLE"

    # practice scenario: private to the learner
    r = c.post(f"/api/v1/calls/{cid}/practice", headers=L)
    assert r.status_code == 200, r.text
    scn = r.json()["data"]["scenario_id"]
    assert c.post(f"/api/v1/calls/{cid}/practice", headers=L).json()["data"] == {"scenario_id": scn, "created": False}
    assert c.get(f"/api/v1/scenarios/{scn}", headers=L).status_code == 200
    assert c.get(f"/api/v1/scenarios/{scn}", headers=R).status_code == 404
    assert scn not in scenarios(c, L) and scn not in [s["id"] for s in c.get("/api/v1/scenarios?include_drafts=true", headers=M).json()["data"]]
    rep = play(c, L, scn)
    assert rep["status"] == "COMPLETED"
    assert c.post("/api/v1/sessions", headers=R, json={"scenario_id": scn, "consent_transcript": True}).status_code == 404

    assert c.delete(f"/api/v1/calls/{cid}", headers=M).status_code == 403
    assert c.delete(f"/api/v1/calls/{cid}", headers=L).status_code == 200


def test_audio_is_split_into_short_chunks(tmp_path):
    import subprocess
    f = tmp_path / "call.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=61", str(f)], check=True)
    chunks, seconds = calls_svc.split_audio(f.read_bytes(), ".mp3")
    assert seconds in (60, 61) and len(chunks) == 3 and all(ch[:4] == b"RIFF" for ch in chunks)
    with pytest.raises(ValueError):
        calls_svc.split_audio(b"not audio", ".mp3")

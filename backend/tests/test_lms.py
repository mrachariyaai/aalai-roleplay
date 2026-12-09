"""Certificates, xAPI, CSV completions and SCORM packages."""
import csv
import io
import json
import zipfile
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import sessions as sessions_router
from app.services import llm, xapi
from tests.test_flow import login

LINES = ["Hi! Thanks for your time. How do you handle this today?", "What happens when that goes wrong?",
         "How often does that happen each month?", "Would a short call on Thursday to walk through it help?"]


def fake_eval(score):
    async def _eval(s, history, metrics, feedback_language="en-IN", focus=None, twist=""):
        data = {"criteria": [{"name": r["name"], "score": score, "evidence": "", "feedback": "ok"} for r in s.rubric],
                "outcome": "achieved" if score >= 7 else "not_achieved", "summary": "s"}
        return llm._finalize_eval(data, s.rubric)
    return _eval


def play(c, H, sid, monkeypatch, score):
    monkeypatch.setattr(sessions_router.llm, "evaluate", fake_eval(score))
    s = c.post("/api/v1/sessions", headers=H, json={"scenario_id": sid, "consent_transcript": True}).json()["data"]["session"]
    for line in LINES:
        c.post(f"/api/v1/sessions/{s['id']}/turn", headers=H, json={"text": line})
    return c.post(f"/api/v1/sessions/{s['id']}/end", headers=H).json()["data"]


def test_certificates_lifecycle(monkeypatch):
    with TestClient(app) as c:
        L, K = login(c, "learner@aalai.local", "learner123"), login(c, "kavya@aalai.local", "learner123")
        M = login(c, "manager@aalai.local", "manager123")
        sid = c.get("/api/v1/scenarios", headers=L).json()["data"][4]["id"]

        assert play(c, L, sid, monkeypatch, 3)["certificate"] is None  # failed: no certificate
        r = play(c, L, sid, monkeypatch, 8)
        cert = r["certificate"]
        assert cert["action"] == "issued" and cert["status"] == "valid" and r["evaluation"]["scoring"]["passed"]
        assert play(c, L, sid, monkeypatch, 8)["certificate"] is None  # same score: unchanged
        up = play(c, L, sid, monkeypatch, 10)["certificate"]
        assert up["action"] == "upgraded" and up["code"] == cert["code"] and up["score"] > cert["score"]

        mine = c.get("/api/v1/certificates", headers=L).json()["data"]
        assert [x["code"] for x in mine if x["scenario_id"] == sid] == [cert["code"]]
        assert c.get(f"/api/v1/sessions/{up['session_id']}", headers=L).json()["data"]["certificate"]["code"] == cert["code"]

        pdf = c.get(f"/api/v1/certificates/{cert['id']}/pdf", headers=L)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and len(pdf.content) > 2000
        assert c.get(f"/api/v1/certificates/{cert['id']}", headers=K).status_code == 404  # other learner

        pub = c.get(f"/api/v1/certificates/verify/{cert['code'].lower()}").json()["data"]  # no auth needed
        assert pub["status"] == "valid" and pub["learner_name"] and "user_id" not in pub and "session_id" not in pub
        assert c.get("/api/v1/certificates/verify/AALAI-AAAA-AAAA-AAAA-AAAA").status_code == 404
        assert c.get("/api/v1/certificates/verify/'; drop table").status_code == 404

        assert c.post(f"/api/v1/certificates/{cert['id']}/revoke", headers=L, json={}).status_code == 403
        assert cert["code"] in [x["code"] for x in c.get("/api/v1/certificates?scope=team", headers=M).json()["data"]]
        rv = c.post(f"/api/v1/certificates/{cert['id']}/revoke", headers=M, json={"reason": "integrity review"}).json()["data"]
        assert rv["status"] == "revoked"
        assert c.get(f"/api/v1/certificates/verify/{cert['code']}").json()["data"]["status"] == "revoked"
        again = play(c, L, sid, monkeypatch, 8)["certificate"]  # passing again after revocation: fresh code
        assert again["action"] == "issued" and again["code"] != cert["code"]

        # deleting the session keeps the certificate
        assert c.delete(f"/api/v1/sessions/{again['session_id']}", headers=L).status_code == 200
        assert c.get(f"/api/v1/certificates/verify/{again['code']}").json()["data"]["status"] == "valid"


def test_lms_exports(monkeypatch):
    with TestClient(app) as c:
        L, M = login(c, "learner@aalai.local", "learner123"), login(c, "manager@aalai.local", "manager123")
        sid = c.get("/api/v1/scenarios", headers=L).json()["data"][5]["id"]
        r = play(c, L, sid, monkeypatch, 9)

        assert c.get("/api/v1/lms/status", headers=L).status_code == 403
        st = c.get("/api/v1/lms/status", headers=M).json()["data"]
        assert st["lrs_configured"] is False and st["scorm_version"] == "1.2"

        stmts = c.get("/api/v1/lms/xapi/statements", headers=M).json()["data"]["statements"]
        mine = [s for s in stmts if s["context"]["extensions"]["https://aalai.ai/xapi/extensions/session_id"] == r["id"]]
        verbs = sorted(s["verb"]["display"]["en-US"] for s in mine)
        assert verbs == ["completed", "earned", "passed"]
        p = next(s for s in mine if s["verb"]["display"]["en-US"] == "passed")
        assert p["result"]["success"] is True and 0.7 <= p["result"]["score"]["scaled"] <= 1
        assert set(p["actor"]) == {"objectType", "name", "mbox"}  # exactly one identifier
        assert p["object"]["id"].endswith(f"/scenarios/{sid}") and p["result"]["duration"].startswith("PT")
        again = c.get("/api/v1/lms/xapi/statements", headers=M).json()["data"]["statements"]
        assert {s["id"] for s in mine} <= {s["id"] for s in again}  # stable ids
        assert c.get("/api/v1/lms/xapi/statements?since=not-a-date", headers=M).status_code == 400
        assert c.get("/api/v1/lms/xapi/statements?since=2999-01-01", headers=M).json()["data"]["count"] == 0
        assert c.post("/api/v1/lms/xapi/sync", headers=M).status_code == 400  # no LRS configured

        res = c.get("/api/v1/lms/completions.csv", headers=M)
        assert res.headers["content-type"].startswith("text/csv")
        rows = list(csv.DictReader(io.StringIO(res.text.lstrip("﻿"))))
        row = next(x for x in rows if x["session_id"] == r["id"])
        assert row["status"] == "passed" and row["certificate_code"].startswith("AALAI-") and row["learner_email"]

        z = c.get(f"/api/v1/lms/scorm/{sid}.zip?mastery=80", headers=M)
        assert z.status_code == 200
        with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
            assert set(zf.namelist()) == {"imsmanifest.xml", "index.html"}
            manifest, html = zf.read("imsmanifest.xml").decode(), zf.read("index.html").decode()
        assert "<schemaversion>1.2</schemaversion>" in manifest and "<adlcp:masteryscore>80</adlcp:masteryscore>" in manifest
        assert "LMSSetValue" in html and "cmi.core.score.raw" in html and json.dumps(sid) in html and "/lms/launch/" in html
        assert c.get("/api/v1/lms/scorm/nope.zip", headers=M).status_code == 404
        assert c.get(f"/api/v1/lms/scorm/{sid}.zip", headers=L).status_code == 403


def test_xapi_push_to_lrs(monkeypatch):
    sent = []

    async def fake_send(statements):
        sent.append(statements)
        return True, "ok"

    monkeypatch.setattr(xapi, "send", fake_send)
    monkeypatch.setattr(sessions_router, "settings", replace(sessions_router.settings, lrs_endpoint="https://lrs.example.test/xapi"))
    with TestClient(app) as c:
        L = login(c, "kavya@aalai.local", "learner123")
        sid = c.get("/api/v1/scenarios", headers=L).json()["data"][6]["id"]
        play(c, L, sid, monkeypatch, 9)
    assert sent and {s["verb"]["display"]["en-US"] for s in sent[0]} >= {"completed", "passed"}


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_lrs_send_handles_http(monkeypatch):
    import httpx

    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        seen["version"] = request.headers.get("x-experience-api-version")
        return httpx.Response(200, json=["id"])

    real = httpx.AsyncClient
    monkeypatch.setattr(xapi.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(xapi, "settings", replace(xapi.settings, lrs_endpoint="https://lrs.test/xapi", lrs_username="k", lrs_password="s"))
    assert await xapi.send([{"id": "x"}]) == (True, "1 statements")
    assert seen["version"] == "1.0.3" and seen["auth"].startswith("Basic ")

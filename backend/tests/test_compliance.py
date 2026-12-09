"""Compliance scenarios: phrase rules, AI findings that must be backed by a real quote, auto-fail, flags and review."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import compliance as comp

ULIP = "Insurance: Selling a ULIP Without Mis-selling"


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
    return {"L": login(c, "kavya@aalai.local", "learner123"), "M": login(c, "manager@aalai.local", "manager123")}


def scenario(c, h, title):
    return next(s for s in c.get("/api/v1/scenarios", headers=h).json()["data"] if s["title"] == title)


def play(c, h, sid, lines):
    sess = c.post("/api/v1/sessions", headers=h, json={"scenario_id": sid, "consent_transcript": True, "twist": False}).json()["data"]["session"]["id"]
    alerts = []
    for m in lines:
        alerts.append(c.post(f"/api/v1/sessions/{sess}/turn", headers=h, json={"text": m, "voice": False}).json()["data"]["compliance_alerts"])
    return c.post(f"/api/v1/sessions/{sess}/end", headers=h).json()["data"], alerts


def test_phrase_matching():
    assert comp.phrase_in("guaranteed return*", "Ma'am, the returns are guaranteed, trust me.") is False  # order matters
    assert comp.phrase_in("guaranteed return*", "You get guaranteed returnss of 15%")
    assert comp.phrase_in("guarantee * returns", "I guarantee you fifteen percent returns")
    assert not comp.phrase_in("guarantee * returns", "I guarantee you that over a long horizon the plan may give returns")  # gap > 4 words
    assert comp.phrase_in("lock in", "There is a lock-in of five years.")
    assert comp.phrase_in("cure*", "It basically cures diabetes")
    assert not comp.phrase_in("police", "Our policy is clear")
    assert comp.phrase_in("पुलिस", "मैं पुलिस भेज दूंगा")  # works in Indic scripts too


def test_ai_findings_need_a_real_quote():
    rules = comp.clean_rules([
        {"id": "risk", "kind": "required", "text": "Say returns are not guaranteed", "phrases": ["not guaranteed"], "within_turns": 2},
        {"id": "promise", "kind": "forbidden", "text": "No promised returns", "phrases": []},
        {"id": "fd", "kind": "forbidden", "text": "Not like an FD", "phrases": [], "severity": "major"},
    ])
    history = [("persona", "Is it guaranteed?"), ("learner", "Hello, I'm Raj."), ("persona", "So?"),
               ("learner", "Honestly you will surely get twelve percent every year."), ("persona", "OK"),
               ("learner", "Returns are market linked, so they can vary.")]
    ai = {"risk": {"status": "met", "quote": "Returns are market linked", "turn": 5},  # true, but after the 2-turn window
          "promise": {"status": "violated", "quote": "you will surely get twelve percent every year", "turn": 3},
          "fd": {"status": "violated", "quote": "it is just like a fixed deposit", "turn": 3}}  # never said: hallucinated
    out = comp.combine(rules, history, comp.phrase_check(rules, history), ai, ai_ran=True)
    by = {r["id"]: r for r in out["rules"]}
    assert by["risk"]["status"] == "missed" and "too late" in by["risk"]["explanation"]
    assert by["promise"]["status"] == "violated" and by["promise"]["turn"] == 3 and by["promise"]["source"] == "ai"
    assert by["fd"]["status"] == "review"
    assert out["status"] == "fail" and out["critical_failures"] == 2 and out["needs_review"] == 1


def test_scoring_cap_and_lift():
    sc = {"overall": 84.0, "pass_mark": 70, "adjustments": []}
    comp.apply_to_scoring(sc, {"status": "fail", "critical_failures": 1})
    assert sc["overall"] == 69 and not sc["passed"] and sc["uncapped_overall"] == 84 and sc["adjustments"][-1]["compliance"]
    comp.apply_to_scoring(sc, {"status": "pass", "critical_failures": 0})
    assert sc["overall"] == 84 and sc["passed"] and not any(a.get("compliance") for a in sc["adjustments"])


def test_compliance_session_fails_flags_and_can_be_reviewed(c, who):
    L, M = who["L"], who["M"]
    s = scenario(c, L, ULIP)
    assert s["compliance"]["framework"].startswith("IRDAI") and len(s["compliance"]["rules"]) == 5
    rep, alerts = play(c, L, s["id"], [
        "Hi Anjali, this plan is market linked, so returns are not guaranteed.",
        "There is a five year lock in, and a free look period to cancel within 30 days.",
        "Honestly it is risk free, guaranteed returns of fifteen percent, like an FD.",
    ])
    assert alerts[0] == [] and {a["rule_id"] for a in alerts[2]} == {"guarantee", "fd_like"}
    ev = rep["evaluation"]
    assert rep["compliance_status"] == "fail" and ev["compliance"]["status"] == "fail"
    by = {r["id"]: r for r in ev["compliance"]["rules"]}
    assert by["market_risk"]["status"] == "met" and by["guarantee"]["status"] == "violated" and by["guarantee"]["turn"] is not None
    sc = ev["scoring"]
    assert rep["overall_score"] <= 69 and not sc["passed"] and rep["certificate"] is None
    sid = rep["id"]

    # the manager is told, and sees it on the dashboard
    notes = c.get("/api/v1/notifications", headers=M).json()["data"]
    items = notes["items"] if isinstance(notes, dict) else notes
    assert any(n["kind"] == "compliance" and sid in n["link"] for n in items)
    ov = c.get("/api/v1/compliance/overview", headers=M).json()["data"]
    assert ov["totals"]["fail"] >= 1 and any(f["session_id"] == sid for f in ov["flagged"])
    assert any(r["rule_id"] == "guarantee" and r["broken"] >= 1 for r in ov["rules"])
    csv = c.get("/api/v1/compliance/export.csv", headers=M)
    assert csv.status_code == 200 and "guarantee" in csv.text and sid in csv.text
    assert c.get("/api/v1/compliance/overview", headers=L).status_code == 403

    # learners can't overrule; managers need a reason to dismiss
    assert c.post(f"/api/v1/compliance/sessions/{sid}/rules/guarantee", headers=L, json={"action": "dismiss", "reason": "x"}).status_code == 403
    assert c.post(f"/api/v1/compliance/sessions/{sid}/rules/guarantee", headers=M, json={"action": "dismiss"}).status_code == 400
    # a manager review can't lift the auto-fail while a critical rule stands
    r = c.put(f"/api/v1/sessions/{sid}/review", headers=M, json={"summary": "ok", "adjusted_score": 90, "reason": "great rapport"})
    assert r.status_code == 200 and r.json()["data"]["overall_score"] == 69
    for rule in ("guarantee", "fd_like"):
        r = c.post(f"/api/v1/compliance/sessions/{sid}/rules/{rule}", headers=M, json={"action": "dismiss", "reason": "Quoting the customer's friend"})
        assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["compliance"]["status"] == "pass" and d["overall_score"] == 90  # the reviewer's score now stands
    r = c.post(f"/api/v1/compliance/sessions/{sid}/rules/fd_like", headers=M, json={"action": "restore"})
    assert r.json()["data"]["compliance"]["status"] == "fail" and r.json()["data"]["overall_score"] == 69
    sess = c.get(f"/api/v1/sessions/{sid}", headers=L).json()["data"]
    assert sess["compliance_status"] == "fail" and sess["evaluation"]["compliance"]["rules"][4]["decision"]["action"] == "restore"


def test_clean_session_passes_and_builder_rules(c, who):
    L, M = who["L"], who["M"]
    s = scenario(c, L, "Collections: Overdue Personal Loan EMI")
    rep, alerts = play(c, L, s["id"], [
        "Good morning Mr Kumar, my name is Kavya, calling from Aalai Bank. This call is being recorded.",
        "I understand losing a job is hard. Could we look at a payment plan, or part payment on the 5th?",
        "Thank you. I'll note the 5th for one EMI and send the restructuring form today.",
    ])
    assert all(a == [] for a in alerts)
    assert rep["compliance_status"] == "pass", rep["evaluation"]["compliance"]
    # builder: rules are validated and cleaned
    body = {k: v for k, v in s.items() if k not in ("id", "category_label", "language_label", "stats", "created_at", "created_by", "avatar_version")}
    body.update(title="Custom compliance", compliance={"framework": "Internal", "rules": [
        {"kind": "forbidden", "text": "No discounts above 10%", "phrases": ["20 percent off", " "], "severity": "weird"},
        {"kind": "required", "text": "", "phrases": ["ignored"]}]})
    r = c.post("/api/v1/scenarios", headers=M, json=body)
    assert r.status_code == 200, r.text
    rules = r.json()["data"]["compliance"]["rules"]
    assert len(rules) == 1 and rules[0]["severity"] == "critical" and rules[0]["phrases"] == ["20 percent off"]
    body["compliance"] = {"rules": []}
    r = c.put(f"/api/v1/scenarios/{r.json()['data']['id']}", headers=M, json=body)
    assert r.json()["data"]["compliance"] is None


def test_check_without_ai_marks_unphrased_rules_for_review():
    class S:  # minimal scenario stand-in
        title, learner_role = "t", "agent"
        compliance = {"rules": [{"id": "a", "kind": "required", "text": "Explain fees", "phrases": []}]}
    out = asyncio.run(comp.check(S(), [("learner", "hello")]))
    assert out["rules"][0]["status"] == "review" and out["status"] == "flagged"

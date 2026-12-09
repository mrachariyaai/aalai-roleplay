"""Persona library, avatars (upload + generated moods) and curveballs."""
import dataclasses
import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import config
from app.main import app
from app.services import avatars


def login(c, email, pw):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": pw})
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def png(color=(120, 60, 200), size=(800, 600)):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def M(c):
    return login(c, "manager@aalai.local", "manager123")


def test_seeded_library_and_crud(c, M):
    L = login(c, "learner@aalai.local", "learner123")
    assert c.get("/api/v1/personas", headers=L).status_code == 403
    lib = c.get("/api/v1/personas", headers=M).json()["data"]
    assert {"Angry customer", "Price-sensitive buyer", "Sceptical CFO"} <= {p["archetype"] for p in lib}
    assert all(p["curveballs"] for p in lib)
    r = c.post("/api/v1/personas", headers=M, json={"name": "Asha", "role": "HR head", "archetype": "Gatekeeper",
                                                    "curveballs": ["Asks for references", "  "], "voice_speaker": "anushka"})
    assert r.status_code == 200, r.text
    p = r.json()["data"]
    assert p["curveballs"] == ["Asks for references"] and p["voice_speaker"] == "priya" and p["avatar_status"] == "none"
    r = c.put(f"/api/v1/personas/{p['id']}", headers=M, json={**p, "team": "Other"})
    assert r.status_code == 403
    assert c.delete(f"/api/v1/personas/{p['id']}", headers=M).status_code == 200


def test_upload_and_generated_moods(c, M, monkeypatch):
    pid = c.post("/api/v1/personas", headers=M, json={"name": "Meera", "role": "CFO"}).json()["data"]["id"]
    assert c.get(f"/api/v1/personas/{pid}/avatar/neutral").status_code == 404
    bad = c.post(f"/api/v1/personas/{pid}/avatar/upload", headers=M, files={"file": ("x.png", b"not an image", "image/png")})
    assert bad.status_code == 400
    r = c.post(f"/api/v1/personas/{pid}/avatar/upload", headers=M, files={"file": ("meera.png", png(), "image/png")})
    assert r.status_code == 200 and r.json()["data"]["avatar_moods"] == ["neutral"]
    img = c.get(f"/api/v1/personas/{pid}/avatar/skeptical")  # falls back to neutral, no auth needed
    assert img.status_code == 200 and img.headers["content-type"] == "image/webp"
    assert Image.open(io.BytesIO(img.content)).size == (512, 512)

    # demo mode: generating needs an OpenAI key
    assert c.post(f"/api/v1/personas/{pid}/avatar/generate", headers=M).status_code == 503

    # with a key: neutral from the upload, other moods as edits of it (OpenAI calls faked)
    from app.routers import personas as router_mod
    monkeypatch.setattr(config, "settings", dataclasses.replace(config.settings, openai_api_key="sk-test"))
    calls = []

    async def fake_edit(base, mood):
        calls.append(mood)
        if mood == "hostile":
            raise RuntimeError("moderation")
        return png((len(mood) * 20 % 255, 100, 100), (1024, 1024))
    monkeypatch.setattr(avatars, "edit_mood", fake_edit)
    r = c.post(f"/api/v1/personas/{pid}/avatar/generate?use_upload=true", headers=M)
    assert r.status_code == 200 and r.json()["data"]["avatar_status"] == "generating"
    for _ in range(50):
        d = c.get(f"/api/v1/personas/{pid}", headers=M).json()["data"]
        if d["avatar_status"] != "generating":
            break
        time.sleep(0.05)
    assert d["avatar_status"] == "ready" and "1 expressions" in d["avatar_error"]
    assert set(d["avatar_moods"]) == {"neutral", "frustrated", "skeptical", "curious", "interested", "convinced"}
    assert set(calls) == {"hostile", "frustrated", "skeptical", "curious", "interested", "convinced"}
    a = c.get(f"/api/v1/personas/{pid}/avatar/convinced").content
    b = c.get(f"/api/v1/personas/{pid}/avatar/hostile").content  # failed mood -> neutral
    assert a != b and b == c.get(f"/api/v1/personas/{pid}/avatar/neutral").content
    assert c.delete(f"/api/v1/personas/{pid}/avatar", headers=M).json()["data"]["avatar_moods"] == []


def test_curveballs_vary_attempts(c, M):
    L = login(c, "kavya@aalai.local", "learner123")
    lib = c.get("/api/v1/personas", headers=M).json()["data"]
    cfo = next(p for p in lib if p["archetype"] == "Sceptical CFO")
    base = c.get("/api/v1/scenarios", headers=M).json()["data"][0]
    body = {k: base[k] for k in ("title", "category", "difficulty", "language", "description", "learner_role", "learner_objective",
                                 "persona_name", "persona_role", "rubric")}
    r = c.post("/api/v1/scenarios", headers=M, json={**body, "title": "Pitch to the CFO", "persona_id": cfo["id"],
                                                     "curveballs": ["Asks about an implementation horror story"]})
    assert r.status_code == 200, r.text
    sid = r.json()["data"]["id"]
    assert r.json()["data"]["curveballs"] == ["Asks about an implementation horror story"]
    seen = set()
    for _ in range(12):
        s = c.post("/api/v1/sessions", headers=L, json={"scenario_id": sid, "consent_transcript": True}).json()["data"]["session"]
        assert s["has_twist"] and s["twist"] is None  # not revealed while practising
        assert s["scenario"]["persona_id"] == cfo["id"]
        c.post(f"/api/v1/sessions/{s['id']}/turn", headers=L, json={"text": "Hello, what keeps you up at night?", "voice": False})
        seen.add(c.post(f"/api/v1/sessions/{s['id']}/end", headers=L).json()["data"]["twist"])
    assert len(seen) >= 2 and seen <= set(cfo["curveballs"]) | {"Asks about an implementation horror story"}
    s = c.post("/api/v1/sessions", headers=L, json={"scenario_id": sid, "consent_transcript": True, "twist": False}).json()["data"]["session"]
    assert not s["has_twist"]


def test_twist_in_prompt():
    from app.models import Scenario
    from app.services.llm import persona_system_prompt
    s = Scenario(title="t", category="sales", persona_name="A", persona_role="B")
    assert "TWIST" not in persona_system_prompt(s)
    assert "Says the budget was cut" in persona_system_prompt(s, twist="Says the budget was cut")


def test_scenario_reports_avatar_only_when_picture_exists(c, M):
    L = login(c, "learner@aalai.local", "learner123")
    sc = next(s for s in c.get("/api/v1/scenarios", headers=L).json()["data"] if s["title"].startswith("Angry Customer"))
    assert sc["persona_id"] and sc["avatar_version"] is None
    c.post(f"/api/v1/personas/{sc['persona_id']}/avatar/upload", headers=M, files={"file": ("v.png", png(), "image/png")})
    sc = c.get(f"/api/v1/scenarios/{sc['id']}", headers=L).json()["data"]
    assert isinstance(sc["avatar_version"], int)
    sid = c.post("/api/v1/sessions", headers=L, json={"scenario_id": sc["id"], "consent_transcript": True}).json()["data"]["session"]["id"]
    assert c.get(f"/api/v1/sessions/{sid}", headers=L).json()["data"]["scenario"]["avatar_version"] == sc["avatar_version"]
    c.delete(f"/api/v1/personas/{sc['persona_id']}/avatar", headers=M)

"""Live streaming voice: turn-taking, streamed persona audio and barge-in (fake Sarvam sockets)."""
import asyncio
from dataclasses import replace

from fastapi.testclient import TestClient
from sqlmodel import Session, select

import app.routers.live as live_router
from app.db import engine
from app.main import app
from app.models import Turn
from app.services import live as live_engine
from app.services import llm, sarvam_stream
from app.services.live import SentenceChunker


class FakeSTT:
    """b"SAY:<text>" -> speech_start, transcript, speech_end.  b"START" -> speech_start only."""

    def __init__(self, language, mode="transcribe"):
        self.q: asyncio.Queue = asyncio.Queue()
        self.received = 0

    async def connect(self):
        pass

    async def send_pcm(self, pcm: bytes):
        self.received += len(pcm)
        if pcm.startswith(b"SAY:"):
            for ev in ({"kind": "speech_start"}, {"kind": "transcript", "text": pcm[4:].decode()}, {"kind": "speech_end"}):
                await self.q.put(ev)
        elif pcm == b"START":
            await self.q.put({"kind": "speech_start"})
        elif pcm == b"END":
            await self.q.put({"kind": "speech_end"})

    async def events(self):
        while True:
            yield await self.q.get()

    async def close(self):
        pass


class FakeTTS:
    sample_rate = 22050

    def __init__(self, *a):
        self.q: asyncio.Queue = asyncio.Queue()
        self.closed = False

    async def connect(self):
        pass

    async def send_text(self, text):
        await self.q.put(text)

    async def flush(self):
        await self.q.put(None)

    async def audio(self):
        while True:
            t = await self.q.get()
            if t is None:
                return
            await asyncio.sleep(0.05)
            yield {"audio": "AAAA", "content_type": "audio/pcm"}

    async def close(self):
        self.closed = True


LONG = ["Look, ", "I really ", "don't have time. ", "We tried three CRMs already. ", "None of them stuck. ",
        "My team just uses WhatsApp. ", "Why would yours be any different? ", "\n[[mood=skeptical;end=false]]"]


async def slow_persona(s, history, twist=""):
    for d in LONG:
        await asyncio.sleep(0.12)
        yield d


def _setup(monkeypatch, persona=slow_persona):
    monkeypatch.setattr(live_router, "settings", replace(live_router.settings, sarvam_api_key="fake"))
    monkeypatch.setattr(sarvam_stream, "make_stt", FakeSTT)
    monkeypatch.setattr(sarvam_stream, "make_tts", FakeTTS)
    if persona:
        monkeypatch.setattr(llm, "persona_reply_stream", persona)


def _start(c):
    tok = c.post("/api/v1/auth/login", json={"email": "kavya@aalai.local", "password": "learner123"}).json()["data"]["token"]
    H = {"Authorization": f"Bearer {tok}"}
    sid = c.get("/api/v1/scenarios", headers=H).json()["data"][0]["id"]
    sess = c.post("/api/v1/sessions", headers=H, json={"scenario_id": sid, "consent_transcript": True}).json()["data"]["session"]["id"]
    return tok, H, sess


def _until(ws, kind, seen):
    while True:
        m = ws.receive_json()
        seen.append(m)
        if m["type"] == kind:
            return m


def _turns(sess):
    with Session(engine) as db:
        return db.exec(select(Turn).where(Turn.session_id == sess).order_by(Turn.id)).all()


def test_sentence_chunker():
    c = SentenceChunker()
    out = c.feed("Hi. That is a fair question! Let me ") + c.feed("explain how it works. And") + c.finish()
    assert out == ["Hi. That is a fair question!", "Let me explain how it works.", "And"]
    assert SentenceChunker().feed("नमस्ते जी, आप कैसे हैं। ठीक") == ["नमस्ते जी, आप कैसे हैं।"]


def test_live_requires_voice_and_auth(monkeypatch):
    with TestClient(app) as c:
        tok, _, sess = _start(c)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token={tok}") as ws:
            assert ws.receive_json()["code"] == "VOICE_UNAVAILABLE"
        _setup(monkeypatch)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token=bad") as ws:
            assert ws.receive_json()["code"] == "UNAUTHORIZED"


def test_live_turn_streams_text_and_audio(monkeypatch):
    _setup(monkeypatch)
    with TestClient(app) as c:
        tok, _, sess = _start(c)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token={tok}") as ws:
            assert ws.receive_json()["type"] == "ready"
            ws.send_bytes(b"SAY:Hi Priya, how do you track wholesale leads today?")
            seen = []
            done = _until(ws, "persona_done", seen)
            kinds = [m["type"] for m in seen]
            assert kinds.index("learner_final") < kinds.index("persona_delta") < kinds.index("persona_done")
            assert "audio" in kinds and "latency" in kinds and "vad" in kinds
            assert done["mood"] == "skeptical" and not done.get("interrupted") and done["tts"] == "sarvam"
            assert "[[" not in "".join(m["text"] for m in seen if m["type"] == "persona_delta")
        t = _turns(sess)
        assert [x.speaker for x in t] == ["persona", "learner", "persona"]
        assert t[-1].text.endswith("different?") and t[-1].mood == "skeptical"


def test_vad_barge_in_cuts_persona(monkeypatch):
    _setup(monkeypatch)
    with TestClient(app) as c:
        tok, _, sess = _start(c)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token={tok}") as ws:
            ws.receive_json()
            ws.send_bytes(b"SAY:Hello, do you have two minutes?")
            seen = []
            first_audio = _until(ws, "audio", seen)
            ws.send_bytes(b"START")  # learner talks over the persona
            intr = _until(ws, "interrupt", seen)
            assert intr["source"] == "vad" and intr["epoch"] > first_audio["epoch"]
            done = _until(ws, "persona_done", seen)
            assert done["interrupted"] is True
            ws.send_bytes(b"SAY:Sorry to cut in, just ten seconds.")
            ws.send_bytes(b"END")
            nxt = _until(ws, "learner_final", seen)
            assert nxt["text"] == "Sorry to cut in, just ten seconds."
            _until(ws, "persona_done", seen)
        t = _turns(sess)
        interrupted = [x for x in t if x.speaker == "persona" and x.text.endswith("—")]
        assert len(interrupted) == 1 and "Look" in interrupted[0].text
        assert "different?" not in interrupted[0].text  # never finished


def test_client_barge_in_and_typed_text(monkeypatch):
    _setup(monkeypatch)
    with TestClient(app) as c:
        tok, _, sess = _start(c)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token={tok}") as ws:
            ws.receive_json()
            ws.send_json({"type": "text", "text": "Quick question about your leads."})
            seen = []
            _until(ws, "persona_delta", seen)
            ws.send_json({"type": "barge_in"})
            assert _until(ws, "interrupt", seen)["source"] == "client"
            assert _until(ws, "persona_done", seen)["interrupted"] is True


def test_barge_in_while_still_playing_marks_turn(monkeypatch):
    async def short(s, history, twist=""):
        yield "Fine, go ahead. "
        yield "\n[[mood=neutral;end=false]]"

    _setup(monkeypatch, short)
    with TestClient(app) as c:
        tok, _, sess = _start(c)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token={tok}") as ws:
            ws.receive_json()
            ws.send_bytes(b"SAY:Can I explain?")
            _until(ws, "persona_done", [])
            ws.send_json({"type": "playback", "state": "started"})  # browser still playing the reply
            ws.send_json({"type": "barge_in"})
            assert _until(ws, "interrupt", [])["source"] == "client"
        assert _turns(sess)[-1].text == "Fine, go ahead. —"

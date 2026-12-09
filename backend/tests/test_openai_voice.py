"""OpenAI voice: provider choice, resampling, realtime transcription events, streamed speech, live turns."""
import array
import asyncio
import base64
import io
import json
import time
import wave
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

import app.routers.live as live_router
import app.routers.scenarios as scenarios_router
from app.config import Settings, settings
from app.main import app
from app.models import Scenario
from app.services import llm, openai_voice, voice
from app.services.openai_voice import OpenAISTTStream, OpenAITTSStream, PcmResampler
from app.services.sarvam_stream import StreamError


def _scenario(**kw) -> Scenario:
    base = dict(title="Cold call", description="", category="sales", difficulty="medium", persona_name="Priya",
                persona_role="Founder", persona_personality="busy", persona_background="", persona_hidden_goals="",
                learner_role="SDR", learner_objective="book a demo", voice_speaker="priya", language="en-IN")
    return Scenario(**{**base, **kw})


def _pcm(samples) -> bytes:
    return array.array("h", samples).tobytes()


def _samples(pcm: bytes) -> list[int]:
    a = array.array("h")
    a.frombytes(pcm)
    return list(a)


# ----------------------------------------------------------------------------- provider choice
@pytest.mark.parametrize("pref,sarvam,openai,expected", [
    ("auto", "s", "o", "sarvam"),
    ("auto", "", "o", "openai"),
    ("auto", "", "", "browser"),
    ("openai", "s", "o", "openai"),
    ("openai", "s", "", "browser"),
    ("sarvam", "", "o", "browser"),
    ("browser", "s", "o", "browser"),
])
def test_voice_provider(pref, sarvam, openai, expected):
    s = Settings(voice_provider_pref=pref, sarvam_api_key=sarvam, openai_api_key=openai)
    assert s.voice_provider == expected
    assert s.live_voice_enabled == (expected != "browser")


def test_meta_reports_openai_voice(monkeypatch):
    monkeypatch.setattr(scenarios_router, "settings", replace(settings, openai_api_key="k", sarvam_api_key=""))
    with TestClient(app) as c:
        p = c.get("/api/v1/scenarios/meta").json()["data"]["providers"]
    assert p["voice"] == "openai" and p["live_voice"] is True


# ----------------------------------------------------------------------------- voice and delivery
def test_voice_matches_speaker_gender_and_mood():
    assert openai_voice.voice_for("priya") in openai_voice.FEMALE_VOICES
    assert openai_voice.voice_for("rahul") in openai_voice.MALE_VOICES
    assert openai_voice.voice_for("anushka") == openai_voice.voice_for("priya")  # legacy name maps to the same speaker
    text = openai_voice.voice_instructions(_scenario(), "frustrated")
    assert "Indian accent" in text and "impatient" in text and "Priya" in text
    hindi = openai_voice.voice_instructions(_scenario(language="hi-IN", voice_pace=1.3), None)
    assert "Hindi" in hindi and "faster" in hindi


def test_transcription_language_options():
    assert openai_voice._transcription_options("hi-IN", False) == {"language": "hi"}
    assert openai_voice._transcription_options("od-IN", False) == {"language": "or"}
    assert openai_voice._transcription_options("unknown", False) == {}
    mixed = openai_voice._transcription_options("hi-IN", True)
    assert "language" not in mixed and "Hindi and English" in mixed["prompt"]


# ----------------------------------------------------------------------------- resampling
def test_resampler_16k_to_24k_is_continuous_across_chunks():
    ramp = list(range(0, 32000, 10))  # 3200 samples
    whole = _samples(PcmResampler(16000, 24000).process(_pcm(ramp)))
    r = PcmResampler(16000, 24000)
    raw = _pcm(ramp)
    pieces = b"".join(r.process(raw[i:i + 333]) for i in range(0, len(raw), 333))  # odd sizes split samples
    chunked = _samples(pieces)
    assert chunked == whole
    assert abs(len(whole) - len(ramp) * 1.5) <= 2
    assert whole == sorted(whole) and whole[0] == 0  # a ramp stays a ramp
    assert all(0 < b - a <= 7 for a, b in zip(whole, whole[1:]))  # step 10 per input sample -> ~6.67 per output


# ----------------------------------------------------------------------------- realtime transcription
class FakeWS:
    def __init__(self, incoming=()):
        self.sent: list[dict] = []
        self.incoming = list(incoming)

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for m in self.incoming:
            yield json.dumps(m)

    async def close(self):
        pass


def test_stt_session_config():
    cfg = OpenAISTTStream("en-IN").session_config()["session"]
    assert cfg["type"] == "transcription"
    inp = cfg["audio"]["input"]
    assert inp["format"] == {"type": "audio/pcm", "rate": 24000}
    assert inp["transcription"]["language"] == "en"
    assert inp["turn_detection"]["type"] == "server_vad"
    assert inp["turn_detection"]["silence_duration_ms"] == settings.live_end_of_turn_ms
    assert "language" not in OpenAISTTStream("hi-IN", code_mix=True).session_config()["session"]["audio"]["input"]["transcription"]


def test_stt_events_and_waiting_for_transcript():
    async def run():
        stt = OpenAISTTStream("en-IN")
        stt._ws = FakeWS([
            {"type": "session.updated", "session": {}},
            {"type": "input_audio_buffer.speech_started", "item_id": "a"},
            {"type": "input_audio_buffer.speech_stopped", "item_id": "a"},
            {"type": "conversation.item.input_audio_transcription.delta", "item_id": "a", "delta": "Hel"},
            {"type": "conversation.item.input_audio_transcription.completed", "item_id": "a", "transcript": " Hello there "},
            {"type": "input_audio_buffer.speech_started", "item_id": "b"},
            {"type": "input_audio_buffer.speech_stopped", "item_id": "b"},
            {"type": "conversation.item.input_audio_transcription.failed", "item_id": "b", "error": {"message": "x"}},
            {"type": "error", "error": {"message": "boom"}},
        ])
        seen = []
        async for ev in stt.events():
            seen.append((ev, stt.awaiting_transcript))
        await stt.send_pcm(_pcm([0] * 1600))
        return seen, stt._ws.sent

    seen, sent = asyncio.run(run())
    assert [(e["kind"], e.get("text"), waiting) for e, waiting in seen] == [
        ("speech_start", None, False),
        ("speech_end", None, True),  # still transcribing: the turn must wait
        ("transcript", "Hello there", False),
        ("speech_start", None, False),
        ("speech_end", None, True),
        ("transcript", "", False),  # failed transcription releases the wait
        ("error", None, False),
    ]
    assert seen[-1][0]["message"] == "boom"
    assert sent[0]["type"] == "input_audio_buffer.append"
    assert abs(len(base64.b64decode(sent[0]["audio"])) - 1600 * 2 * 1.5) <= 4


# ----------------------------------------------------------------------------- streamed speech
class FakeSpeech:
    """Stands in for client.audio.speech: records requests, streams odd-sized PCM chunks."""

    def __init__(self, fail=False):
        self.requests: list[dict] = []
        self.fail = fail
        self.with_streaming_response = self

    def create(self, **kw):
        self.requests.append(kw)
        fake = self
        n = len(self.requests)

        class Resp:
            async def __aenter__(self):
                if fake.fail:
                    raise RuntimeError("rate limited")
                return self

            async def __aexit__(self, *a):
                return False

            async def iter_bytes(self, size):
                for _ in range(3):
                    await asyncio.sleep(0.01)
                    yield bytes([n]) * 7  # odd length: samples must not be split between messages

        return Resp()


def _patch_client(monkeypatch, speech):
    client = type("C", (), {"audio": type("A", (), {"speech": speech})()})()
    monkeypatch.setattr(openai_voice, "_openai", lambda: client)
    monkeypatch.setattr(openai_voice, "settings", replace(settings, openai_api_key="k"))


def test_tts_speaks_first_sentence_at_once_then_rest_in_one_request(monkeypatch):
    speech = FakeSpeech()
    _patch_client(monkeypatch, speech)

    async def run():
        tts = OpenAITTSStream(_scenario(), "skeptical")
        await tts.connect()
        chunks = []

        async def pump():
            async for c in tts.audio():
                chunks.append(base64.b64decode(c["audio"]))

        task = asyncio.create_task(pump())
        await tts.send_text("Look, I don't have time. ")
        await asyncio.sleep(0)
        first_started = len(speech.requests)
        await tts.send_text("We tried three CRMs. ")
        await tts.send_text("None stuck. ")
        await tts.flush()
        await task
        await tts.close()
        return first_started, chunks

    first_started, chunks = asyncio.run(run())
    assert first_started == 1
    assert [r["input"] for r in speech.requests] == ["Look, I don't have time.", "We tried three CRMs. None stuck."]
    r = speech.requests[0]
    assert r["response_format"] == "pcm" and r["voice"] in openai_voice.FEMALE_VOICES and "doubtful" in r["instructions"]
    assert all(len(c) % 2 == 0 for c in chunks)
    audio = b"".join(chunks)
    assert audio == b"\x01" * 20 + b"\x02" * 20  # in speaking order; the final odd byte of each request is dropped


def test_tts_error_surfaces(monkeypatch):
    _patch_client(monkeypatch, FakeSpeech(fail=True))

    async def run():
        tts = OpenAITTSStream(_scenario())
        await tts.send_text("Hello there, who is this? ")
        await tts.flush()
        async for _ in tts.audio():
            pass

    with pytest.raises(StreamError, match="rate limited"):
        asyncio.run(run())


def test_rest_tts_returns_wav(monkeypatch):
    class Speech:
        async def create(self, **kw):
            self.kw = kw
            return type("R", (), {"content": b"\x00\x01" * 2400})()

    speech = Speech()
    _patch_client(monkeypatch, speech)
    clips = asyncio.run(openai_voice.text_to_speech("Hello.", _scenario(voice_speaker="rahul"), "convinced"))
    with wave.open(io.BytesIO(base64.b64decode(clips[0]))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (24000, 1, 2400)
    assert speech.kw["voice"] in openai_voice.MALE_VOICES and "friendly" in speech.kw["instructions"]


def test_speak_uses_openai_and_falls_back_to_browser(monkeypatch):
    monkeypatch.setattr(voice, "settings", replace(settings, openai_api_key="k", sarvam_api_key=""))

    async def ok(text, s, mood=None):
        return ["UklGRg=="]

    async def down(text, s, mood=None):
        raise voice.VoiceUnavailable("quota")

    monkeypatch.setattr(openai_voice, "text_to_speech", ok)
    assert asyncio.run(voice.speak("Hi", _scenario())) == {"audios": ["UklGRg=="], "tts": "openai"}
    monkeypatch.setattr(openai_voice, "text_to_speech", down)
    assert asyncio.run(voice.speak("Hi", _scenario())) == {"audios": [], "tts": "browser"}


# ----------------------------------------------------------------------------- push-to-talk and live, end to end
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


def test_push_to_talk_audio_uses_openai(monkeypatch):
    monkeypatch.setattr(voice, "settings", replace(settings, openai_api_key="k", sarvam_api_key=""))
    calls = {}

    async def stt(audio, filename, content_type, language, code_mix=False):
        calls["stt"] = (filename, language, code_mix)
        return {"transcript": "Do you have two minutes?", "language_code": language}

    async def tts(text, s, mood=None):
        calls["tts_mood"] = mood
        return ["UklGRg=="]

    monkeypatch.setattr(openai_voice, "speech_to_text", stt)
    monkeypatch.setattr(openai_voice, "text_to_speech", tts)
    with TestClient(app) as c:
        _, H, sess = _start(c)
        r = c.post(f"/api/v1/sessions/{sess}/turn/audio", headers=H, files={"audio": ("turn.webm", b"webm-bytes", "audio/webm")})
    d = r.json()["data"]
    assert d["learner_text"] == "Do you have two minutes?" and d["tts"] == "openai" and d["audios"] == ["UklGRg=="]
    assert calls["stt"][0] == "turn.webm" and calls["tts_mood"] == d["mood"]


class FakeOpenAISTT:
    """Mimics OpenAI's ordering: speech_end first, the transcript a moment later.

    b"SAY:<text>"  -> speech_start, speech_end, (delay) transcript
    b"PART:<text>" -> transcript only (an earlier stretch's text landing while the learner is still talking)
    b"START" / b"END" -> speech_start / speech_end with a transcript still owed
    b"DONE:<text>" -> the owed transcript arrives
    """

    commit_delay_ms = 0

    def __init__(self, language, code_mix=False):
        self.q: asyncio.Queue = asyncio.Queue()
        self.waiting = 0

    @property
    def awaiting_transcript(self):
        return self.waiting > 0

    async def connect(self):
        pass

    async def send_pcm(self, pcm: bytes):
        if pcm.startswith(b"SAY:"):
            await self.q.put({"kind": "speech_start"})
            self.waiting += 1
            await self.q.put({"kind": "speech_end"})
            await asyncio.sleep(0.15)
            self.waiting -= 1
            await self.q.put({"kind": "transcript", "text": pcm[4:].decode()})
        elif pcm.startswith(b"PART:"):
            await self.q.put({"kind": "transcript", "text": pcm[5:].decode()})
        elif pcm.startswith(b"DONE:"):
            self.waiting -= 1
            await self.q.put({"kind": "transcript", "text": pcm[5:].decode()})
        elif pcm == b"START":
            await self.q.put({"kind": "speech_start"})
        elif pcm == b"END":
            self.waiting += 1
            await self.q.put({"kind": "speech_end"})

    async def events(self):
        while True:
            yield await self.q.get()

    async def close(self):
        pass


class FakeOpenAITTS:
    name = "openai"
    sample_rate = 24000
    made: list = []

    def __init__(self, scenario, mood=None):
        FakeOpenAITTS.made.append(mood)
        self.q: asyncio.Queue = asyncio.Queue()

    async def connect(self):
        pass

    async def send_text(self, text):
        await self.q.put(text)

    async def flush(self):
        await self.q.put(None)

    async def audio(self):
        while (t := await self.q.get()) is not None:
            yield {"audio": "AAAA", "content_type": "audio/pcm"}

    async def close(self):
        pass


async def _short_persona(s, history, twist=""):
    yield "Fine, two minutes. "
    yield "\n[[mood=curious;end=false]]"


def _live_setup(monkeypatch):
    monkeypatch.setattr(live_router, "settings", replace(live_router.settings, openai_api_key="k", sarvam_api_key=""))
    monkeypatch.setattr(openai_voice, "make_stt", FakeOpenAISTT)
    monkeypatch.setattr(openai_voice, "make_tts", FakeOpenAITTS)
    monkeypatch.setattr(llm, "persona_reply_stream", _short_persona)
    FakeOpenAITTS.made = []


def test_live_turn_with_openai_voice(monkeypatch):
    _live_setup(monkeypatch)
    with TestClient(app) as c:
        tok, _, sess = _start(c)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token={tok}") as ws:
            assert ws.receive_json()["type"] == "ready"
            ws.send_bytes(b"SAY:Hi Priya, do you have two minutes?")
            seen = []
            final = _until(ws, "learner_final", seen)
            assert final["text"] == "Hi Priya, do you have two minutes?"
            done = _until(ws, "persona_done", seen)
            assert done["tts"] == "openai" and done["mood"] == "curious"
            assert any(m["type"] == "audio" and m["sample_rate"] == 24000 for m in seen)
            ws.send_bytes(b"SAY:Great, thanks.")
            _until(ws, "persona_done", seen)
    assert FakeOpenAITTS.made[0] and FakeOpenAITTS.made[-1] == "curious"  # the voice's tone follows the persona's mood


def test_live_waits_for_the_last_transcript_before_answering(monkeypatch):
    _live_setup(monkeypatch)
    with TestClient(app) as c:
        tok, _, sess = _start(c)
        with c.websocket_connect(f"/api/v1/sessions/{sess}/live?token={tok}") as ws:
            ws.receive_json()
            ws.send_bytes(b"START")
            ws.send_bytes(b"PART:First part")  # earlier stretch's text arrives while the learner keeps talking
            ws.send_bytes(b"END")  # turn over, but the second stretch is still being transcribed
            time.sleep(0.3)  # long enough for an unguarded commit to answer "First part" alone
            ws.send_bytes(b"DONE:and the second part")
            final = _until(ws, "learner_final", [])
            assert final["text"] == "First part and the second part"

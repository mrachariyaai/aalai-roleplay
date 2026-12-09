"""OpenAI speech services: the persona's voice when Sarvam is not configured (or VOICE_PROVIDER=openai).

Push-to-talk (REST)
  speech_to_text   audio clip -> transcript              OPENAI_STT_MODEL (default gpt-4o-transcribe)
  text_to_speech   reply -> one base64 WAV clip          OPENAI_TTS_MODEL (default gpt-4o-mini-tts)

Live, hands-free (streaming)
  OpenAISTTStream  wss://api.openai.com/v1/realtime?intent=transcription
      send  session.update {session: {type: "transcription", audio.input: 24 kHz PCM + server VAD + model}}
            input_audio_buffer.append {audio: <b64 PCM16 24 kHz>}   (the browser's 16 kHz audio is resampled here)
      recv  input_audio_buffer.speech_started | input_audio_buffer.speech_stopped {item_id}
            conversation.item.input_audio_transcription.completed {item_id, transcript} | ...failed
            error {error: {message}}
  OpenAITTSStream  gpt-4o-mini-tts streamed as 24 kHz PCM. The first sentence is synthesized at once so the
                   persona starts talking quickly; the rest of the reply goes in one request at flush(), so it
                   keeps a single intonation. Requests start as soon as their text is known and play in order.

The voice follows the persona: a female or male voice to match the scenario's speaker, an Indian accent,
and a tone that follows the persona's current mood.
"""
from __future__ import annotations

import array
import asyncio
import base64
import io
import json
import logging
import sys
import time
import wave
import zlib
from collections.abc import AsyncIterator
from typing import Any, Optional

from ..config import LANGUAGES, SPEAKERS, resolve_speaker, settings
from ..models import Scenario
from . import llm
from .sarvam import VoiceUnavailable  # one error type for every voice provider
from .sarvam_stream import StreamError, _ssl_context

log = logging.getLogger("aalai.openai.voice")

BROWSER_RATE = 16000     # what the live client streams
REALTIME_RATE = 24000    # realtime transcription input
TTS_SAMPLE_RATE = 24000  # gpt-4o-mini-tts "pcm" output
CHUNK_BYTES = 4800       # 100 ms of 24 kHz PCM16 per audio message
TRANSCRIPT_WAIT_S = 4.0  # stop waiting for a transcript that never arrives

FEMALE_VOICES = ("marin", "coral", "sage", "shimmer", "nova")
MALE_VOICES = ("cedar", "ash", "echo", "verse", "onyx")

MOOD_TONE = {
    "hostile": "openly irritated and curt, with a hard edge",
    "frustrated": "impatient and clipped, clearly short on time",
    "skeptical": "guarded and doubtful, a little flat",
    "neutral": "even and matter-of-fact",
    "curious": "engaged and a little warmer, genuinely asking",
    "interested": "warm and attentive, leaning in",
    "convinced": "relaxed, friendly and positive",
}


def _openai():
    """The shared async OpenAI client (tests replace this)."""
    return llm._openai()


def _require_key() -> None:
    if not settings.openai_api_key:
        raise VoiceUnavailable("OPENAI_API_KEY is not configured")


# ----------------------------------------------------------------------------- voice and delivery
def voice_for(speaker: Optional[str]) -> str:
    """An OpenAI voice matching the scenario's speaker: same gender, and always the same voice for that speaker."""
    name = resolve_speaker(speaker)
    pool = MALE_VOICES if SPEAKERS.get(name) == "male" else FEMALE_VOICES
    return pool[zlib.crc32(name.encode()) % len(pool)]


def voice_instructions(s: Scenario, mood: Optional[str] = None) -> str:
    """How the persona should sound: accent, delivery and a tone that follows the mood."""
    lang = s.language or "en-IN"
    if lang.startswith("en"):
        accent = "Speak English with a natural Indian accent."
    else:
        accent = f"Speak natural, everyday {LANGUAGES.get(lang, lang)}, the way people in India talk."
    pace = s.voice_pace or 1.0
    speed = " Speak a little faster than usual." if pace >= 1.15 else " Speak a little slower than usual." if pace <= 0.85 else ""
    tone = MOOD_TONE.get(mood or "neutral", MOOD_TONE["neutral"])
    return (f"You are {s.persona_name} ({s.persona_role}) on a live call. {accent} "
            "Sound like a real person talking, not someone reading aloud: natural rhythm and small pauses, no announcer voice. "
            f"Tone: {tone}.{speed}")


def _instructions_kw(instructions: str) -> dict[str, str]:
    """Only the gpt-4o TTS models take delivery instructions (tts-1 rejects them)."""
    return {"instructions": instructions} if settings.openai_tts_model.startswith("gpt-") else {}


def _transcription_options(language: Optional[str], code_mix: bool) -> dict[str, str]:
    """Pin the language (ISO 639-1), or describe the mix when the learner code-mixes with English."""
    code = (language or "").split("-")[0].lower()
    code = {"od": "or"}.get(code, code)
    if code_mix:
        lang_name = LANGUAGES.get(language or "", "Hindi").split(" (")[0]
        return {"prompt": f"The speaker mixes {lang_name} and English in the same sentence. Keep English words in English."}
    return {"language": code} if len(code) == 2 else {}


def _wav(pcm: bytes, rate: int = TTS_SAMPLE_RATE) -> bytes:
    """Wrap mono PCM16 in a WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


# ----------------------------------------------------------------------------- push-to-talk (REST)
async def speech_to_text(audio: bytes, filename: str, content_type: str, language: Optional[str],
                         code_mix: bool = False) -> dict[str, str]:
    """Transcribe a push-to-talk clip. Returns {"transcript", "language_code"}."""
    _require_key()
    try:
        r = await _openai().audio.transcriptions.create(
            model=settings.openai_stt_model,
            file=(filename or "turn.webm", audio, content_type or "audio/webm"),
            **_transcription_options(language, code_mix),
        )
    except Exception as e:  # noqa: BLE001
        raise VoiceUnavailable(f"OpenAI transcription error: {e}") from e
    return {"transcript": (getattr(r, "text", "") or "").strip(), "language_code": language or ""}


async def text_to_speech(text: str, s: Scenario, mood: Optional[str] = None) -> list[str]:
    """Synthesize a persona line. Returns one base64 WAV clip (a list, like the Sarvam client)."""
    _require_key()
    try:
        r = await _openai().audio.speech.create(
            model=settings.openai_tts_model, voice=voice_for(s.voice_speaker), input=text[:4000],
            response_format="pcm", **_instructions_kw(voice_instructions(s, mood)),
        )
        pcm = r.content
    except Exception as e:  # noqa: BLE001
        raise VoiceUnavailable(f"OpenAI TTS error: {e}") from e
    return [base64.b64encode(_wav(pcm)).decode()]


# ----------------------------------------------------------------------------- live (streaming)
class PcmResampler:
    """Linear-interpolation resampler for mono PCM16 little-endian audio, continuous across chunks."""

    def __init__(self, src_rate: int, dst_rate: int) -> None:
        self.step = src_rate / dst_rate
        self.pos = 0.0  # where the next output sample falls, counted from self.prev
        self.prev: Optional[int] = None
        self.odd = b""  # a trailing half sample from the previous chunk

    def process(self, pcm: bytes) -> bytes:
        """Resample one chunk; the last input sample is held back to interpolate across the boundary."""
        data = self.odd + pcm
        cut = len(data) - len(data) % 2
        self.odd = data[cut:]
        samples = array.array("h")
        samples.frombytes(data[:cut])
        if not samples:
            return b""
        if sys.byteorder == "big":
            samples.byteswap()
        buf = samples if self.prev is None else array.array("h", [self.prev]) + samples
        out = array.array("h")
        pos, last = self.pos, len(buf) - 1
        while pos < last:
            i = int(pos)
            out.append(int(round(buf[i] + (buf[i + 1] - buf[i]) * (pos - i))))
            pos += self.step
        self.pos, self.prev = pos - last, buf[-1]
        if sys.byteorder == "big":
            out.byteswap()
        return out.tobytes()


class OpenAISTTStream:
    """Continuous recognition over OpenAI's realtime transcription socket. Yields the same events as SarvamSTTStream.

    OpenAI ends a turn itself after LIVE_END_OF_TURN_MS of silence, so the conversation answers as soon as
    that turn's transcript arrives (commit_delay_ms = 0) and holds off while `awaiting_transcript` is true.
    """

    commit_delay_ms = 0

    def __init__(self, language: str, code_mix: bool = False) -> None:
        self.language, self.code_mix = language, code_mix
        self._ws = None
        self._resampler = PcmResampler(BROWSER_RATE, REALTIME_RATE)
        self._waiting: dict[str, float] = {}  # item_id -> when its speech stopped

    def session_config(self) -> dict[str, Any]:
        """The session.update message: 24 kHz PCM in, server-side voice activity detection, transcription model."""
        return {"type": "session.update", "session": {"type": "transcription", "audio": {"input": {
            "format": {"type": "audio/pcm", "rate": REALTIME_RATE},
            "noise_reduction": {"type": "near_field"},
            "transcription": {"model": settings.openai_stt_model, **_transcription_options(self.language, self.code_mix)},
            "turn_detection": {"type": "server_vad", "threshold": 0.5, "prefix_padding_ms": 300,
                               "silence_duration_ms": settings.live_end_of_turn_ms},
        }}}}

    async def connect(self) -> None:
        """Open the transcription socket and configure the session."""
        if not settings.openai_api_key:
            raise StreamError("OPENAI_API_KEY is not configured")
        from websockets.asyncio.client import connect

        url = f"{settings.openai_realtime_url}?intent=transcription"
        try:
            self._ws = await connect(
                url,
                additional_headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                ssl=_ssl_context() if url.startswith("wss://") else None,
                max_size=8 * 1024 * 1024,
                open_timeout=15,
                ping_interval=20,
            )
            await self._ws.send(json.dumps(self.session_config()))
        except Exception as e:  # noqa: BLE001
            raise StreamError(f"Could not connect to OpenAI realtime transcription: {e}") from e

    async def send_pcm(self, pcm: bytes) -> None:
        """Send a chunk of 16 kHz mono PCM16 LE audio (resampled to 24 kHz)."""
        out = self._resampler.process(pcm)
        if out:
            await self._ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(out).decode()}))

    @property
    def awaiting_transcript(self) -> bool:
        """True while a finished stretch of speech is still being transcribed."""
        now = time.monotonic()
        self._waiting = {k: t for k, t in self._waiting.items() if now - t < TRANSCRIPT_WAIT_S}
        return bool(self._waiting)

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """Yield {"kind": "speech_start"|"speech_end"|"transcript"|"error", ...} until the socket closes."""
        async for raw in self._ws:
            try:
                msg = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            kind, item = msg.get("type"), msg.get("item_id") or ""
            if kind == "input_audio_buffer.speech_started":
                yield {"kind": "speech_start"}
            elif kind == "input_audio_buffer.speech_stopped":
                self._waiting[item] = time.monotonic()  # set before speech_end, so the turn waits for the text
                yield {"kind": "speech_end"}
            elif kind == "conversation.item.input_audio_transcription.completed":
                self._waiting.pop(item, None)
                yield {"kind": "transcript", "text": (msg.get("transcript") or "").strip(), "language": self.language}
            elif kind == "conversation.item.input_audio_transcription.failed":
                self._waiting.pop(item, None)
                log.warning("OpenAI transcription failed: %s", (msg.get("error") or {}).get("message"))
                yield {"kind": "transcript", "text": "", "language": self.language}
            elif kind == "error":
                err = msg.get("error") or {}
                yield {"kind": "error", "message": err.get("message") or str(err)}

    async def close(self) -> None:
        """Close the socket."""
        if self._ws is not None:
            try:
                await asyncio.wait_for(self._ws.close(), timeout=2)
            except Exception:  # noqa: BLE001
                pass


class OpenAITTSStream:
    """Streams the persona's reply as speech while the LLM is still writing it (same interface as SarvamTTSStream)."""

    name = "openai"
    sample_rate = TTS_SAMPLE_RATE

    def __init__(self, scenario: Scenario, mood: Optional[str] = None) -> None:
        self.voice = voice_for(scenario.voice_speaker)
        self.instructions = voice_instructions(scenario, mood)
        self._parts: asyncio.Queue = asyncio.Queue()  # one chunk queue per request, in speaking order; None ends
        self._tasks: list[asyncio.Task] = []
        self._rest = ""
        self._started = False

    async def connect(self) -> None:
        """Nothing to open: each request is its own streamed HTTP call."""
        _require_key()

    async def send_text(self, text: str) -> None:
        """The first sentence is spoken at once; later text waits for flush() and goes as one request."""
        if not text.strip():
            return
        if self._started:
            self._rest += text
            return
        self._started = True
        self._request(text)

    async def flush(self) -> None:
        """Synthesize the rest of the reply and mark the end of the audio."""
        if self._rest.strip():
            self._request(self._rest)
        self._rest = ""
        self._parts.put_nowait(None)

    def _request(self, text: str) -> None:
        q: asyncio.Queue = asyncio.Queue()
        self._parts.put_nowait(q)
        self._tasks.append(asyncio.create_task(self._synthesize(text.strip(), q)))

    async def _synthesize(self, text: str, q: asyncio.Queue) -> None:
        carry = b""
        try:
            async with _openai().audio.speech.with_streaming_response.create(
                model=settings.openai_tts_model, voice=self.voice, input=text, response_format="pcm",
                **_instructions_kw(self.instructions),
            ) as r:
                async for chunk in r.iter_bytes(CHUNK_BYTES):
                    data = carry + chunk
                    cut = len(data) - len(data) % 2  # never split a sample across messages
                    carry = data[cut:]
                    if cut:
                        q.put_nowait(data[:cut])
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            q.put_nowait(StreamError(f"OpenAI TTS error: {e}"))
        finally:
            q.put_nowait(None)

    async def audio(self) -> AsyncIterator[dict[str, Any]]:
        """Yield {"audio": b64 PCM16, "content_type"} chunks in speaking order until flush()'s end marker."""
        while (part := await self._parts.get()) is not None:
            while (chunk := await part.get()) is not None:
                if isinstance(chunk, Exception):
                    raise chunk
                yield {"audio": base64.b64encode(chunk).decode(), "content_type": "audio/pcm"}

    async def close(self) -> None:
        """Abort any synthesis still running (also used on barge-in)."""
        for t in self._tasks:
            if not t.done():
                t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


# Factories (tests replace these with fakes).
def make_stt(language: str, code_mix: bool = False) -> OpenAISTTStream:
    """Create a realtime transcription stream."""
    return OpenAISTTStream(language, code_mix)


def make_tts(scenario: Scenario, mood: Optional[str] = None) -> OpenAITTSStream:
    """Create a streaming speech stream for the scenario's persona."""
    return OpenAITTSStream(scenario, mood)

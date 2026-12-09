"""Sarvam AI streaming (WebSocket) speech services used by live, hands-free roleplay.

Protocol (from Sarvam's official SDK, `sarvamai`):

Speech-to-text  wss://api.sarvam.ai/speech-to-text/ws?language-code=..&model=saaras:v3&vad_signals=true...
  header  Api-Subscription-Key
  send    {"audio": {"data": <b64>, "sample_rate": 16000, "encoding": "audio/wav"}}   (PCM16 via input_audio_codec)
          {"type": "flush"}
  recv    {"type": "events", "data": {"signal_type": "START_SPEECH" | "END_SPEECH", ...}}
          {"type": "data",   "data": {"transcript": "...", "language_code": "hi-IN", ...}}
          {"type": "error",  "data": {"error": "...", "code": "..."}}

Text-to-speech  wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v3&send_completion_event=true
  send    {"type": "config", "data": {"language_code", "speaker", "pace", "output_audio_codec", "speech_sample_rate"}}
          {"type": "text", "data": {"text": "..."}}   (any number)
          {"type": "flush"}
  recv    {"type": "audio", "data": {"audio": <b64>, "content_type": "audio/..."}}
          {"type": "event", "data": {"event_type": "final"}}
          {"type": "error", "data": {"message": "..."}}
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import ssl
import urllib.parse
from collections.abc import AsyncIterator
from typing import Any, Optional

from ..config import resolve_speaker, settings

log = logging.getLogger("aalai.sarvam.stream")

STT_SAMPLE_RATE = 16000


class StreamError(RuntimeError):
    """Raised when a Sarvam streaming connection fails."""


def _ssl_context() -> ssl.SSLContext:
    """Default trust store, plus SSL_CERT_FILE / REQUESTS_CA_BUNDLE when set (corporate proxies)."""
    import os

    ctx = ssl.create_default_context()
    for var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        path = os.getenv(var)
        if path and os.path.exists(path):
            ctx.load_verify_locations(path)
    return ctx


async def _connect(url: str):
    """Open a WebSocket to Sarvam with the subscription-key header."""
    if not settings.voice_enabled:
        raise StreamError("SARVAM_API_KEY is not configured")
    from websockets.asyncio.client import connect

    try:
        return await connect(
            url,
            additional_headers={"Api-Subscription-Key": settings.sarvam_api_key},
            ssl=_ssl_context() if url.startswith("wss://") else None,
            max_size=8 * 1024 * 1024,
            open_timeout=15,
            ping_interval=20,
        )
    except Exception as e:  # noqa: BLE001
        raise StreamError(f"Could not connect to Sarvam streaming: {e}") from e


class SarvamSTTStream:
    """Continuous speech recognition with voice-activity events."""

    def __init__(self, language: str, mode: str = "transcribe"):
        self.language, self.mode = language, mode
        self._ws = None

    async def connect(self) -> None:
        """Open the recognition socket."""
        params = {
            "language-code": self.language or "unknown",
            "model": settings.sarvam_stt_model,
            "sample_rate": str(STT_SAMPLE_RATE),
            "input_audio_codec": "pcm_s16le",
            "vad_signals": "true",
            "high_vad_sensitivity": "true",
            "flush_signal": "true",
        }
        if settings.sarvam_stt_model.startswith("saaras"):
            params["mode"] = self.mode
        self._ws = await _connect(f"{settings.sarvam_ws_url}/speech-to-text/ws?{urllib.parse.urlencode(params)}")

    async def send_pcm(self, pcm: bytes) -> None:
        """Send a chunk of 16 kHz mono PCM16 little-endian audio."""
        msg = {"audio": {"data": base64.b64encode(pcm).decode(), "sample_rate": STT_SAMPLE_RATE, "encoding": "audio/wav"}}
        await self._ws.send(json.dumps(msg))

    async def flush(self) -> None:
        """Force-finalize any partial transcript."""
        await self._ws.send(json.dumps({"type": "flush"}))

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """Yield {"kind": "speech_start"|"speech_end"|"transcript"|"error", ...} until the socket closes."""
        async for raw in self._ws:
            try:
                msg = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            mtype, data = msg.get("type"), msg.get("data") or {}
            if mtype == "events":
                sig = data.get("signal_type")
                if sig == "START_SPEECH":
                    yield {"kind": "speech_start"}
                elif sig == "END_SPEECH":
                    yield {"kind": "speech_end"}
            elif mtype == "data":
                text = (data.get("transcript") or "").strip()
                if text:
                    yield {"kind": "transcript", "text": text, "language": data.get("language_code")}
            elif mtype == "error":
                yield {"kind": "error", "message": data.get("error") or data.get("message") or str(data)}

    async def close(self) -> None:
        """Close the socket."""
        if self._ws is not None:
            await self._ws.close()


class SarvamTTSStream:
    """Incremental speech synthesis: feed text as the LLM writes it, receive audio as it is generated."""

    name = "sarvam"

    def __init__(self, language: str, speaker: Optional[str], pace: float = 1.0):
        self.language, self.speaker, self.pace = language, speaker, pace
        self.sample_rate = settings.live_tts_sample_rate
        self._ws = None

    async def connect(self) -> None:
        """Open the synthesis socket and send the voice configuration."""
        q = urllib.parse.urlencode({"model": settings.sarvam_tts_model, "send_completion_event": "true"})
        self._ws = await _connect(f"{settings.sarvam_ws_url}/text-to-speech/ws?{q}")
        await self._ws.send(json.dumps({"type": "config", "data": {
            "language_code": self.language,
            "speaker": resolve_speaker(self.speaker),
            "pace": self.pace,
            "output_audio_codec": "linear16",
            "speech_sample_rate": self.sample_rate,
            "min_buffer_size": 30,
            "max_chunk_length": 200,
        }}))

    async def send_text(self, text: str) -> None:
        """Queue text for synthesis."""
        if text.strip():
            await self._ws.send(json.dumps({"type": "text", "data": {"text": text}}))

    async def flush(self) -> None:
        """Synthesize whatever text is still buffered."""
        await self._ws.send(json.dumps({"type": "flush"}))

    async def audio(self) -> AsyncIterator[dict[str, Any]]:
        """Yield {"audio": b64, "content_type": str} chunks until the completion event."""
        async for raw in self._ws:
            try:
                msg = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue
            mtype, data = msg.get("type"), msg.get("data") or {}
            if mtype == "audio" and data.get("audio"):
                yield {"audio": data["audio"], "content_type": data.get("content_type") or "audio/pcm"}
            elif mtype == "event" and data.get("event_type") == "final":
                return
            elif mtype == "error":
                raise StreamError(data.get("message") or str(data))

    async def close(self) -> None:
        """Close the socket (also used to abort synthesis on barge-in)."""
        if self._ws is not None:
            try:
                await asyncio.wait_for(self._ws.close(), timeout=2)
            except Exception:  # noqa: BLE001
                pass


# Factories (tests replace these with fakes).
def make_stt(language: str, mode: str = "transcribe") -> SarvamSTTStream:
    """Create a speech-to-text stream ("codemix" mode for Hinglish-style speech)."""
    return SarvamSTTStream(language, mode)


def make_tts(language: str, speaker: Optional[str], pace: float) -> SarvamTTSStream:
    """Create a text-to-speech stream."""
    return SarvamTTSStream(language, speaker, pace)

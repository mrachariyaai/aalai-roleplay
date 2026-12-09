"""Sarvam AI speech services: Speech-to-Text (saarika) and Text-to-Speech (bulbul).

Docs: https://docs.sarvam.ai  — auth header `api-subscription-key`.
"""
from __future__ import annotations

import re
from typing import Optional

import httpx

from ..config import resolve_speaker, settings


class VoiceUnavailable(RuntimeError):
    """Raised when Sarvam is not configured or the upstream call fails."""


_HEADERS = lambda: {"api-subscription-key": settings.sarvam_api_key}  # noqa: E731
_TTS_CHUNK = 450  # keep each request well under the per-request character limit


async def speech_to_text(audio: bytes, filename: str, content_type: str, language: Optional[str],
                         mode: str = "transcribe") -> dict[str, str]:
    """Transcribe a learner's audio clip. Returns {"transcript", "language_code"}.

    `language` may be a BCP-47 code like "hi-IN" or "unknown" for auto-detection.
    The REST endpoint is meant for short clips (push-to-talk turns, < ~30s).
    """
    if not settings.voice_enabled:
        raise VoiceUnavailable("SARVAM_API_KEY is not configured")
    data = {"model": settings.sarvam_stt_model, "language_code": language or "unknown"}
    if settings.sarvam_stt_model.startswith("saaras"):
        data["mode"] = mode  # "codemix" keeps English words in Latin script for Hinglish etc.
    files = {"file": (filename or "audio.webm", audio, content_type or "audio/webm")}
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(f"{settings.sarvam_base_url}/speech-to-text", headers=_HEADERS(), data=data, files=files)
    if r.status_code >= 400:
        raise VoiceUnavailable(f"Sarvam STT error {r.status_code}: {r.text[:300]}")
    body = r.json()
    return {"transcript": (body.get("transcript") or "").strip(), "language_code": body.get("language_code") or language or ""}


def _chunk_text(text: str, limit: int = _TTS_CHUNK) -> list[str]:
    """Split text on sentence boundaries (incl. Devanagari danda) into <= limit-char chunks."""
    sentences = re.split(r"(?<=[.!?।])\s+", text.strip())
    chunks: list[str] = []
    buf = ""
    for s in sentences:
        while len(s) > limit:  # hard-split very long sentences
            chunks.append(s[:limit])
            s = s[limit:]
        if len(buf) + len(s) + 1 > limit and buf:
            chunks.append(buf)
            buf = s
        else:
            buf = f"{buf} {s}".strip()
    if buf:
        chunks.append(buf)
    return chunks


async def text_to_speech(text: str, language: str, speaker: Optional[str] = None, pace: float = 1.0) -> list[str]:
    """Synthesize persona speech. Returns a list of base64-encoded WAV clips to play in order."""
    if not settings.voice_enabled:
        raise VoiceUnavailable("SARVAM_API_KEY is not configured")
    audios: list[str] = []
    async with httpx.AsyncClient(timeout=60) as client:
        for chunk in _chunk_text(text):
            payload = {
                "text": chunk,
                "target_language_code": language,
                "speaker": resolve_speaker(speaker),
                "model": settings.sarvam_tts_model,
                "pace": pace,
            }
            r = await client.post(f"{settings.sarvam_base_url}/text-to-speech", headers=_HEADERS(), json=payload)
            if r.status_code >= 400:
                raise VoiceUnavailable(f"Sarvam TTS error {r.status_code}: {r.text[:300]}")
            audios.extend(r.json().get("audios") or [])
    return audios

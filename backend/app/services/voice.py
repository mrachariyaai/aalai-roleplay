"""The persona's voice, from whichever provider settings.voice_provider names.

sarvam   Sarvam AI speech-to-text and text-to-speech (strongest for Indian languages)
openai   OpenAI transcription and gpt-4o-mini-tts
browser  no server voice: the browser's own speech synthesis and recognition, push-to-talk only
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from ..config import settings
from ..models import Scenario
from . import openai_voice, sarvam, sarvam_stream

log = logging.getLogger("aalai.voice")

VoiceUnavailable = sarvam.VoiceUnavailable


async def speak(text: str, s: Scenario, mood: Optional[str] = None) -> dict[str, Any]:
    """Synthesize a persona line: {"audios": [base64 WAV, ...], "tts": provider}. Falls back to the browser's voice."""
    provider = settings.voice_provider
    try:
        if provider == "sarvam":
            return {"audios": await sarvam.text_to_speech(text, s.language, s.voice_speaker, s.voice_pace), "tts": "sarvam"}
        if provider == "openai":
            return {"audios": await openai_voice.text_to_speech(text, s, mood), "tts": "openai"}
    except VoiceUnavailable as e:
        log.info("TTS fallback to browser: %s", e)
    return {"audios": [], "tts": "browser"}


async def transcribe(audio: bytes, filename: str, content_type: str, language: Optional[str],
                     code_mix: bool = False) -> dict[str, str]:
    """Transcribe a push-to-talk clip: {"transcript", "language_code"}. Raises VoiceUnavailable."""
    if settings.voice_provider == "openai":
        return await openai_voice.speech_to_text(audio, filename, content_type, language, code_mix)
    return await sarvam.speech_to_text(audio, filename, content_type, language,
                                       mode="codemix" if code_mix else "transcribe")


def make_stt(provider: str, language: str, code_mix: bool = False) -> Any:
    """A streaming recognizer for live mode."""
    if provider == "openai":
        return openai_voice.make_stt(language, code_mix)
    return sarvam_stream.make_stt(language, "codemix" if code_mix else "transcribe")


def make_tts(provider: str, scenario: Scenario, language: str, mood: Optional[str] = None) -> Any:
    """A streaming synthesizer for one live persona reply."""
    if provider == "openai":
        return openai_voice.make_tts(scenario, mood)
    return sarvam_stream.make_tts(language, scenario.voice_speaker, scenario.voice_pace)

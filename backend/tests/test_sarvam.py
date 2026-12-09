"""Verify the Sarvam request/response contract with a mocked HTTP transport."""
import asyncio
import json

import httpx

from app.services import sarvam


def _patch(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(sarvam.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(sarvam, "settings", sarvam.settings.__class__(sarvam_api_key="test-key"))


def test_stt_request_shape(monkeypatch):
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["key"] = str(req.url), req.headers.get("api-subscription-key")
        seen["body"] = req.content
        return httpx.Response(200, json={"transcript": " नमस्ते ", "language_code": "hi-IN"})

    _patch(monkeypatch, handler)
    out = asyncio.run(sarvam.speech_to_text(b"RIFF....", "t.webm", "audio/webm", "hi-IN"))
    assert out == {"transcript": "नमस्ते", "language_code": "hi-IN"}
    assert seen["url"].endswith("/speech-to-text") and seen["key"] == "test-key"
    assert b'name="language_code"' in seen["body"] and b"hi-IN" in seen["body"] and b'name="file"' in seen["body"]


def test_tts_chunks_and_payload(monkeypatch):
    payloads = []

    def handler(req: httpx.Request):
        payloads.append(json.loads(req.content))
        return httpx.Response(200, json={"audios": ["UklGRg=="]})

    _patch(monkeypatch, handler)
    long_text = "यह एक वाक्य है। " * 60  # > 450 chars -> multiple chunks
    audios = asyncio.run(sarvam.text_to_speech(long_text, "hi-IN", "karun", 1.1))
    assert len(audios) == len(payloads) > 1
    p = payloads[0]
    assert p["target_language_code"] == "hi-IN" and p["speaker"] == "rahul"  # legacy bulbul:v2 voice mapped to bulbul:v3 and p["pace"] == 1.1
    assert all(len(x["text"]) <= 450 for x in payloads)


def test_tts_error_raises(monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(429, json={"error": "rate limited"}))
    try:
        asyncio.run(sarvam.text_to_speech("hi", "en-IN"))
        assert False, "expected VoiceUnavailable"
    except sarvam.VoiceUnavailable as e:
        assert "429" in str(e)

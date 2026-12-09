"""Smoke-test Sarvam streaming STT + TTS with your real key (reads backend/.env).

    cd backend && python scripts/check_sarvam_streaming.py

1. Streams a sentence through streaming TTS (bulbul) and reports time-to-first-audio.
2. Feeds that audio back into streaming STT (saaras) and prints the transcript + VAD events.
"""
import asyncio
import base64
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services.sarvam_stream import SarvamSTTStream, SarvamTTSStream  # noqa: E402

TEXT = {"en-IN": "Hello, this is a quick streaming voice check. Can you hear me clearly?",
        "hi-IN": "नमस्ते, यह स्ट्रीमिंग आवाज़ की जाँच है। क्या आप मुझे साफ़ सुन पा रहे हैं?"}


async def main(lang: str) -> None:
    if not settings.voice_enabled:
        sys.exit("SARVAM_API_KEY is not set in backend/.env")
    tts = SarvamTTSStream(lang, settings.sarvam_default_speaker, 1.0)
    tts.sample_rate = 16000  # so the audio can go straight back into STT
    t0 = time.monotonic()
    await tts.connect()
    await tts.send_text(TEXT[lang])
    await tts.flush()
    pcm, first = b"", None
    async for chunk in tts.audio():
        first = first or time.monotonic() - t0
        raw = base64.b64decode(chunk["audio"])
        pcm += raw[44:] if raw[:4] == b"RIFF" else raw
    await tts.close()
    print(f"TTS ok: first audio {first*1000:.0f} ms, {len(pcm)/32000:.1f}s of audio ({settings.sarvam_tts_model})")

    stt = SarvamSTTStream(lang)
    await stt.connect()

    async def feed():
        silence = b"\x00\x00" * 1600
        for i in range(0, len(pcm), 3200):
            await stt.send_pcm(pcm[i:i + 3200])
            await asyncio.sleep(0.1)
        for _ in range(15):
            await stt.send_pcm(silence)
            await asyncio.sleep(0.1)
        await stt.flush()

    feeder = asyncio.create_task(feed())
    try:
        async with asyncio.timeout(20):
            async for ev in stt.events():
                print("STT event:", ev)
                if ev["kind"] == "transcript":
                    break
    finally:
        feeder.cancel()
        await stt.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "en-IN"))

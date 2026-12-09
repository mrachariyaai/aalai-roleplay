"""Live, hands-free voice conversation with barge-in.

Pipeline per learner turn (voice = Sarvam or OpenAI, see services/voice.py):
    mic PCM ──► streaming STT (VAD events + transcripts)
            ──► end-of-turn (silence for LIVE_END_OF_TURN_MS)
            ──► OpenAI streaming persona reply ──► sentence chunks ──► streaming TTS ──► audio to browser

Barge-in: if the learner starts speaking while the persona is generating or still being played, the
persona's reply task is cancelled, TTS is aborted, the browser is told to drop queued audio, and the
partial line is stored ending in "—" so the persona knows it was cut off.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any, Optional

from sqlmodel import Session, select

from .. import audit
from ..config import settings
from ..db import engine
from ..models import RoleplaySession, Scenario, Turn
from . import llm, voice

log = logging.getLogger("aalai.live")

Send = Callable[[dict[str, Any]], Awaitable[None]]
_SENTENCE_END = re.compile(r"[.!?।…]+[\"')\]]*\s")
INTERRUPTED = "—"


class SentenceChunker:
    """Groups streamed text into speakable chunks (sentences, or clauses for long run-ons)."""

    def __init__(self, min_chars: int = 12, max_chars: int = 140) -> None:
        self.buf, self.min_chars, self.max_chars = "", min_chars, max_chars

    def feed(self, text: str) -> list[str]:
        """Add text and return any complete chunks."""
        self.buf += text
        out: list[str] = []
        while True:
            m = next((m for m in _SENTENCE_END.finditer(self.buf) if m.end() >= self.min_chars), None)
            if m:
                out.append(self.buf[: m.end()].strip())
                self.buf = self.buf[m.end():]
                continue
            if len(self.buf) > self.max_chars:
                cut = max(self.buf.rfind(",", 0, self.max_chars), self.buf.rfind(" ", 0, self.max_chars))
                cut = cut if cut > self.min_chars else self.max_chars
                out.append(self.buf[: cut + 1].strip())
                self.buf = self.buf[cut + 1:]
                continue
            return [c for c in out if c]

    def finish(self) -> list[str]:
        """Return whatever text remains."""
        rest, self.buf = self.buf.strip(), ""
        return [rest] if rest else []


class LiveConversation:
    """State machine for one live roleplay connection."""

    def __init__(self, session_id: str, user_id: str, scenario: Scenario, language: str,
                 send: Send, stt: Any, twist: str = "", voice_provider: str = "sarvam", mood: str = "neutral") -> None:
        self.session_id, self.user_id, self.scenario, self.language = session_id, user_id, scenario, language
        self.twist, self.voice_provider, self.mood = twist, voice_provider, mood
        self.send, self.stt = send, stt
        self.epoch = 0  # bumps on every interruption; stale audio carries an old epoch
        self.persona_task: Optional[asyncio.Task] = None
        self.commit_task: Optional[asyncio.Task] = None
        self.stt_task: Optional[asyncio.Task] = None
        self.client_playing = False
        self.user_speaking = False
        self.speech_started: Optional[float] = None
        self.speech_ms = 0
        self.pending: list[str] = []
        self.closed = False
        self.over = False

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        """Begin consuming recognition events."""
        self.stt_task = asyncio.create_task(self._stt_loop())
        await self.send({"type": "ready", "end_of_turn_ms": settings.live_end_of_turn_ms,
                         "tts_sample_rate": settings.live_tts_sample_rate})

    async def close(self) -> None:
        """Tear everything down (connection closed)."""
        self.closed = True
        for t in (self.commit_task, self.persona_task, self.stt_task):
            if t and not t.done():
                t.cancel()
        for t in (self.persona_task,):
            if t:
                try:
                    await t
                except BaseException:  # noqa: BLE001
                    pass
        try:
            await self.stt.close()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ inputs
    async def on_audio(self, pcm: bytes) -> None:
        """Forward a mic chunk to speech recognition (ignored once the conversation is over)."""
        if not self.over:
            await self.stt.send_pcm(pcm)

    async def on_client_message(self, msg: dict[str, Any]) -> None:
        """Handle control messages from the browser."""
        kind = msg.get("type")
        if kind == "barge_in":  # browser-side VAD heard the learner over the persona
            await self.barge_in("client")
        elif kind == "playback":
            self.client_playing = msg.get("state") == "started"
        elif kind == "text":  # typed message in live mode
            text = str(msg.get("text", "")).strip()[:4000]
            if text and not self.over:
                await self.barge_in("text")
                self.pending.append(text)
                await self._commit()

    # ------------------------------------------------------------------ recognition
    async def _stt_loop(self) -> None:
        try:
            async for ev in self.stt.events():
                kind = ev["kind"]
                if kind == "speech_start":
                    self.user_speaking, self.speech_started = True, time.monotonic()
                    self._cancel_commit()
                    await self.send({"type": "vad", "state": "start"})
                    await self.barge_in("vad")
                elif kind == "speech_end":
                    self.user_speaking = False
                    if self.speech_started:
                        self.speech_ms += int((time.monotonic() - self.speech_started) * 1000)
                    await self.send({"type": "vad", "state": "end"})
                    self._schedule_commit()
                elif kind == "transcript":
                    if ev["text"]:  # an empty transcript (noise) still lets a waiting turn go ahead
                        self.pending.append(ev["text"])
                        await self.send({"type": "transcript", "text": " ".join(self.pending)})
                    if not self.user_speaking:
                        self._schedule_commit()
                elif kind == "error":
                    await self.send({"type": "error", "code": "STT_ERROR", "message": ev.get("message", "")})
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("STT stream ended: %s", e)
            if not self.closed:
                await self.send({"type": "error", "code": "STT_DISCONNECTED", "message": str(e)})

    def _cancel_commit(self) -> None:
        if self.commit_task and not self.commit_task.done():
            self.commit_task.cancel()

    def _schedule_commit(self) -> None:
        """Answer after a short silence; any new speech cancels this.

        Recognizers that detect the end of a turn themselves (OpenAI) set commit_delay_ms = 0 and report
        awaiting_transcript while the last stretch of speech is still being transcribed.
        """
        self._cancel_commit()
        delay_ms = getattr(self.stt, "commit_delay_ms", settings.live_end_of_turn_ms)

        async def later() -> None:
            await asyncio.sleep(delay_ms / 1000)
            if getattr(self.stt, "awaiting_transcript", False):
                return  # the transcript's arrival schedules the commit again
            await self._commit()

        self.commit_task = asyncio.create_task(later())

    async def _commit(self) -> None:
        """Close the learner's turn and start the persona's reply."""
        text = " ".join(self.pending).strip()
        self.pending = []
        if not text or self.over:
            return
        audio_ms, self.speech_ms = self.speech_ms or None, 0
        learner_turns = self._store_learner(text, audio_ms)
        await self.send({"type": "learner_final", "text": text, "turns_used": learner_turns})
        from .compliance import live_alerts
        if (alerts := live_alerts(self.scenario, text)):
            await self.send({"type": "compliance_alert", "alerts": alerts})
        self.persona_task = asyncio.create_task(self._respond(learner_turns, time.monotonic()))

    # ------------------------------------------------------------------ barge-in
    async def barge_in(self, source: str) -> None:
        """Stop the persona immediately if it is talking (or about to)."""
        generating = self.persona_task is not None and not self.persona_task.done()
        if not generating and not self.client_playing:
            return
        self.epoch += 1
        self.client_playing = False
        await self.send({"type": "interrupt", "epoch": self.epoch, "source": source})
        if generating:
            self.persona_task.cancel()
            try:
                await self.persona_task
            except BaseException:  # noqa: BLE001
                pass
        else:
            self._mark_last_persona_interrupted()

    # ------------------------------------------------------------------ persona
    async def _respond(self, learner_turns: int, t0: float) -> None:
        epoch = self.epoch
        spoken: list[str] = []  # text actually handed to TTS (what the learner could have heard)
        shown = ""
        tts = None
        audio_task: Optional[asyncio.Task] = None
        first_audio_ms: Optional[int] = None
        raw = ""
        try:
            try:
                tts = voice.make_tts(self.voice_provider, self.scenario, self.language, self.mood)
                await tts.connect()
            except Exception as e:  # noqa: BLE001
                log.warning("Streaming TTS unavailable, falling back to browser voice: %s", e)
                tts = None

            async def pump_audio() -> None:
                nonlocal first_audio_ms
                async for chunk in tts.audio():
                    if epoch != self.epoch:
                        return
                    if first_audio_ms is None:
                        first_audio_ms = int((time.monotonic() - t0) * 1000)
                        await self.send({"type": "latency", "first_audio_ms": first_audio_ms})
                    self.client_playing = True
                    await self.send({"type": "audio", "epoch": epoch, "data": chunk["audio"],
                                     "content_type": chunk["content_type"], "sample_rate": tts.sample_rate})

            if tts:
                audio_task = asyncio.create_task(pump_audio())

            history = self._history()
            filt, chunker = llm.MarkerFilter(), SentenceChunker()
            async for delta in llm.persona_reply_stream(self.scenario, history, twist=self.twist):
                raw += delta
                visible = filt.feed(delta)
                if visible:
                    shown += visible
                    await self.send({"type": "persona_delta", "epoch": epoch, "text": visible})
                    for sentence in chunker.feed(visible):
                        spoken.append(sentence)
                        if tts:
                            await tts.send_text(sentence + " ")
            tail = filt.finish()
            if tail:
                shown += tail
                await self.send({"type": "persona_delta", "epoch": epoch, "text": tail})
            for sentence in chunker.feed(tail) + chunker.finish():
                spoken.append(sentence)
                if tts:
                    await tts.send_text(sentence + " ")
            if tts:
                await tts.flush()
                await audio_task

            text, mood, end = llm.parse_marker(raw)
            text = (text or shown.strip() or "…").rstrip("—").rstrip() or "…"  # "—" is reserved for real interruptions
            limit = learner_turns >= self.scenario.max_turns
            self._store_persona(text, mood)
            self.mood = mood
            self.over = end or limit
            await self.send({"type": "persona_done", "epoch": epoch, "text": text, "mood": mood,
                             "conversation_over": self.over, "limit_reached": limit,
                             "tts": getattr(tts, "name", "sarvam") if tts else "browser", "first_audio_ms": first_audio_ms})
        except asyncio.CancelledError:
            partial = " ".join(spoken).strip() or shown.strip()
            if partial:
                self._store_persona(partial.rstrip(" .,") + INTERRUPTED, None)
            await self._safe_send({"type": "persona_done", "epoch": epoch, "text": partial, "interrupted": True})
        except Exception as e:  # noqa: BLE001
            log.exception("Persona reply failed")
            await self._safe_send({"type": "error", "code": "PERSONA_ERROR", "message": str(e)})
        finally:
            if audio_task and not audio_task.done():
                audio_task.cancel()
            if tts:
                await tts.close()

    async def _safe_send(self, msg: dict[str, Any]) -> None:
        if not self.closed:
            try:
                await self.send(msg)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ persistence
    def _history(self) -> list[tuple[str, str]]:
        with Session(engine) as db:
            turns = db.exec(select(Turn).where(Turn.session_id == self.session_id).order_by(Turn.id)).all()
            return [(t.speaker, t.text) for t in turns]

    def _store_learner(self, text: str, audio_ms: Optional[int]) -> int:
        with Session(engine) as db:
            db.add(Turn(session_id=self.session_id, speaker="learner", text=text, audio_ms=audio_ms))
            db.commit()
            return len(db.exec(select(Turn).where(Turn.session_id == self.session_id,
                                                  Turn.speaker == "learner")).all())

    def _store_persona(self, text: str, mood: Optional[str]) -> None:
        with Session(engine) as db:
            db.add(Turn(session_id=self.session_id, speaker="persona", text=text, mood=mood))
            rs = db.get(RoleplaySession, self.session_id)
            if rs and mood:
                rs.persona_mood = mood
                db.add(rs)
            db.commit()

    def _mark_last_persona_interrupted(self) -> None:
        """The reply was fully generated but the learner cut in while it was still playing."""
        with Session(engine) as db:
            last = db.exec(select(Turn).where(Turn.session_id == self.session_id).order_by(Turn.id.desc())).first()
            if last and last.speaker == "persona" and not last.text.endswith(INTERRUPTED):
                last.text = last.text.rstrip() + " " + INTERRUPTED
                db.add(last)
                audit.emit(db, "PERSONA_INTERRUPTED", actor=self.user_id, session_id=self.session_id, commit=False)
                db.commit()

"""Real-call analysis: turn an uploaded recording or transcript into speaker turns, mask personal data,
score it on the same rubric as roleplays, and pull out the customer's objections for a practice scenario.

Audio is converted and split with ffmpeg, transcribed chunk by chunk with Sarvam (never written to the
database), and split into rep / customer turns by the LLM.
"""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from ..config import settings
from ..models import Scenario
from . import llm, sarvam

MAX_AUDIO_BYTES = 60 * 1024 * 1024
MAX_AUDIO_SECONDS = 60 * 60
MAX_TRANSCRIPT_CHARS = 120_000
CHUNK_SECONDS = 25  # Sarvam's synchronous STT handles clips up to ~30 s

# ----------------------------------------------------------------------------- personal data
_REDACTIONS: list[tuple[str, re.Pattern[str]]] = [
    ("[email]", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("[upi]", re.compile(r"\b[\w.-]{2,}@(?:ok\w+|ybl|ibl|axl|paytm|upi|apl|icici|sbi|hdfcbank|axisbank)\b", re.I)),
    ("[card]", re.compile(r"\b(?:\d[ -]?){12,18}\d\b")),
    ("[aadhaar]", re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b")),
    ("[pan]", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("[phone]", re.compile(r"(?<!\d)(?:\+?91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)")),
    ("[phone]", re.compile(r"(?<!\d)\+\d{1,3}[ -]?\d{3,4}[ -]?\d{3,4}[ -]?\d{3,4}(?!\d)")),
]


def redact(text: str) -> tuple[str, int]:
    """Mask emails, UPI ids, card / Aadhaar / PAN numbers and phone numbers. Returns (text, count)."""
    n = 0
    for label, rx in _REDACTIONS:
        text, k = rx.subn(label, text)
        n += k
    return text, n


# ----------------------------------------------------------------------------- transcripts
_TS = r"(?:\[?\(?\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?\)?\]?)"
_CUE_TIME = re.compile(r"^\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}\s*-->\s*")
_VOICE = re.compile(r"<v(?:\.[^ >]*)?\s+([^>]+)>(.*?)(?:</v>|$)", re.S)
_LINE = re.compile(rf"^\s*(?:{_TS}\s*[-–]?\s*)?([^:\n]{{1,40}}?)\s*(?:{_TS})?\s*:\s+(.+)$")
_LABEL_THEN_TS = re.compile(rf"^\s*([^\n]{{1,40}}?)\s+{_TS}\s*$")  # Zoom/Otter style: "Priya Sharma  00:01:12" then text


@dataclass
class Parsed:
    turns: list[tuple[str, str]] = field(default_factory=list)  # (speaker label, text)

    @property
    def speakers(self) -> list[str]:
        return list(dict.fromkeys(s for s, _ in self.turns))


def _append(out: list[tuple[str, str]], speaker: str, text: str) -> None:
    text = re.sub(r"<[^>]+>", "", text).strip()
    if not text:
        return
    if out and out[-1][0] == speaker:
        out[-1] = (speaker, f"{out[-1][1]} {text}")
    else:
        out.append((speaker, text))


def parse_transcript(raw: str) -> Parsed:
    """Understands `Name: text` lines (with optional timestamps), WebVTT / SRT exports (Teams `<v Name>`,
    Zoom `Name: text`) and Otter-style `Name 00:12` headers. Unlabelled text gives a single "?" speaker."""
    raw = raw.replace("\r\n", "\n").replace("﻿", "")
    out: list[tuple[str, str]] = []
    pending: Optional[str] = None
    for line in raw.split("\n"):
        s = line.strip()
        if not s or s.upper().startswith("WEBVTT") or s.isdigit() or _CUE_TIME.match(s) or s.startswith(("NOTE", "STYLE")):
            continue
        if (vs := _VOICE.findall(s)):
            for who, text in vs:
                _append(out, who.strip(), text)
            pending = None
            continue
        if (m := _LABEL_THEN_TS.match(s)) and not s.endswith((".", "?", "!")):
            pending = m.group(1).strip()
            continue
        m = _LINE.match(s)
        if m and not re.fullmatch(r"\d+", m.group(1)) and len(m.group(1).split()) <= 5:
            pending = None
            _append(out, m.group(1).strip(), m.group(2))
        elif pending:
            _append(out, pending, s)
        else:
            _append(out, out[-1][0] if out else "?", re.sub(rf"^{_TS}\s*", "", s))
    return Parsed(out)


# ----------------------------------------------------------------------------- audio
def _ffprobe_seconds(path: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path],
                       capture_output=True, text=True, timeout=60)
    try:
        return float(r.stdout.strip())
    except ValueError:
        raise ValueError("Could not read the recording. Upload an MP3, WAV, M4A, OGG or WebM file.")


def split_audio(blob: bytes, suffix: str) -> tuple[list[bytes], int]:
    """Convert to 16 kHz mono WAV and cut into CHUNK_SECONDS pieces. Files live only in a temp dir."""
    with tempfile.TemporaryDirectory(prefix="aalai-call-") as d:
        src = os.path.join(d, "in" + (suffix if re.fullmatch(r"\.[a-z0-9]{1,5}", suffix or "") else ".bin"))
        Path(src).write_bytes(blob)
        seconds = _ffprobe_seconds(src)
        if seconds > MAX_AUDIO_SECONDS:
            raise ValueError(f"Recordings can be up to {MAX_AUDIO_SECONDS // 60} minutes long.")
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-ac", "1", "-ar", "16000", "-f", "segment",
                            "-segment_time", str(CHUNK_SECONDS), "-c:a", "pcm_s16le", os.path.join(d, "c%04d.wav")],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise ValueError("Could not decode the recording.")
        chunks = [Path(d, f).read_bytes() for f in sorted(os.listdir(d)) if f.startswith("c") and f.endswith(".wav")]
    return chunks, int(seconds)


async def transcribe_chunks(chunks: list[bytes], language: str) -> str:
    sem = asyncio.Semaphore(3)

    async def one(i: int, b: bytes) -> str:
        async with sem:
            r = await sarvam.speech_to_text(b, f"chunk{i}.wav", "audio/wav", language, mode="codemix")
            return r["transcript"]

    parts = await asyncio.gather(*(one(i, b) for i, b in enumerate(chunks)))
    return " ".join(p for p in parts if p)


# ----------------------------------------------------------------------------- rubric
DEFAULT_RUBRIC = [
    {"name": "Opening & Rapport", "description": "Professional greeting, sets the purpose, builds trust early", "weight": 1},
    {"name": "Discovery & Listening", "description": "Open questions, follows up, acknowledges what the customer says", "weight": 2},
    {"name": "Handling Objections", "description": "Acknowledges concerns, explores them and answers with substance", "weight": 2},
    {"name": "Clarity & Value", "description": "Explains clearly, ties the offer or answer to the customer's needs", "weight": 2},
    {"name": "Next Step / Resolution", "description": "Ends with a clear, agreed next step or resolution", "weight": 1},
]
ROLE = {
    "sales": ("Sales representative", "Customer / prospect"),
    "customer_service": ("Support agent", "Customer"),
    "collections": ("Collections agent", "Borrower"),
    "healthcare": ("Healthcare professional", "Patient"),
    "interview": ("Interviewer", "Candidate"),
    "leadership": ("Manager", "Team member"),
    "negotiation": ("Negotiator", "Counterpart"),
    "hr": ("HR partner", "Employee"),
}


def rubric_scenario(category: str, language: str, base: Optional[Scenario]) -> Scenario:
    """Score against a chosen scenario's rubric, or a general one for the category."""
    if base:
        return base.model_copy(update={"language": language})
    rep, cust = ROLE.get(category, ("Representative", "Customer"))
    import json
    return Scenario(id="real-call", title="Real conversation", category=category, language=language,
                    learner_role=rep, learner_objective="Understand the other person's needs and reach a good outcome.",
                    persona_name="Customer", persona_role=cust, rubric_json=json.dumps(DEFAULT_RUBRIC))


# ----------------------------------------------------------------------------- LLM steps
async def split_speakers(text: str, category: str) -> list[tuple[str, str]]:
    """Unlabelled text (audio transcript or pasted blob) -> [("learner"|"persona", text)]."""
    rep, cust = ROLE.get(category, ("Representative", "Customer"))
    if not settings.llm_enabled:
        sents = [s for s in re.split(r"(?<=[.?!।])\s+", text) if s.strip()]
        return [("learner" if i % 2 == 0 else "persona", s) for i, s in enumerate(sents)]
    data = await llm._json_chat([
        {"role": "system", "content": (
            f"You split a raw, often unpunctuated transcript of a two-person call into speaker turns. One speaker is the {rep} "
            f"(label REP), the other the {cust} (label CUSTOMER). Decide by meaning, not by alternating mechanically: the REP "
            "introduces themselves and their company, asks questions about the customer's situation, explains, reassures and "
            "proposes next steps; the CUSTOMER answers questions about their own business, raises concerns and objections "
            "(price, timing, trust, effort), and agrees or refuses. A turn ends when the other person starts replying; "
            "acknowledgements like 'samajh sakta hoon' / 'I understand' usually start the REP's reply to an objection. "
            "Keep every word exactly as given, in order (do not translate, correct, drop or summarise anything). "
            'Return JSON {"turns":[{"speaker":"REP|CUSTOMER","text":"..."}]}.')},
        {"role": "user", "content": text[:MAX_TRANSCRIPT_CHARS]},
    ], settings.openai_eval_model, temperature=0)
    out: list[tuple[str, str]] = []
    for t in data.get("turns") or []:
        if isinstance(t, dict) and str(t.get("text", "")).strip():
            _append(out, "learner" if str(t.get("speaker", "")).upper() == "REP" else "persona", str(t["text"]))
    return out


async def pick_rep(parsed: Parsed, category: str) -> str:
    """Which labelled speaker is the trainee? (LLM; the first speaker in demo mode.)"""
    speakers = parsed.speakers
    if len(speakers) < 2 or not settings.llm_enabled:
        return speakers[0] if speakers else "?"
    rep, _ = ROLE.get(category, ("Representative", "Customer"))
    sample = "\n".join(f"{s}: {t[:200]}" for s, t in parsed.turns[:30])
    data = await llm._json_chat([
        {"role": "system", "content": f'Which speaker is the {rep}? Answer JSON {{"speaker": "<exact label>"}}.'},
        {"role": "user", "content": f"Speakers: {speakers}\n\n{sample}"},
    ], settings.openai_model, temperature=0)
    return data.get("speaker") if data.get("speaker") in speakers else speakers[0]


async def insights(history: list[tuple[str, str]], category: str, language: str) -> dict[str, Any]:
    """Who the customer was, their objections and how each was handled, and a brief for a practice scenario."""
    if not settings.llm_enabled:
        qs = [t for sp, t in history if sp == "persona" and ("?" in t or any(w in t.lower() for w in ("but", "expensive", "price", "not sure")))]
        objections = [{"objection": q[:160], "how_handled": "", "handled_well": False} for q in qs[:4]]
        return {"customer_profile": "A customer weighing up the offer.", "objections": objections,
                "practice_brief": "Practise this customer: " + "; ".join(o["objection"] for o in objections)[:600]}
    rep, cust = ROLE.get(category, ("Representative", "Customer"))
    transcript = "\n".join(f"{'REP' if s == 'learner' else 'CUSTOMER'}: {t}" for s, t in history)
    data = await llm._json_chat([
        {"role": "system", "content": (
            f"You analyse a real call between a {rep} (REP) and a {cust} (CUSTOMER). Return JSON: "
            '{"customer_profile":"<who they are, situation, temperament; no names or personal details>",'
            '"objections":[{"objection":"<concern in the customer\'s words>","how_handled":"<what the REP did>","handled_well":true|false}],'
            '"practice_brief":"<one paragraph brief for an AI roleplay that recreates this customer and these objections, '
            'so the rep can practise the parts that went badly>"}. '
            f"Write in {llm._lang_name(language)}; keep quotes in the original language. Never include personal data.")},
        {"role": "user", "content": transcript[:MAX_TRANSCRIPT_CHARS]},
    ], settings.openai_eval_model, temperature=0.2)
    obj = [o for o in data.get("objections") or [] if isinstance(o, dict) and o.get("objection")]
    return {"customer_profile": str(data.get("customer_profile", "")), "objections": obj[:8],
            "practice_brief": str(data.get("practice_brief", ""))}


@dataclass
class FakeTurn:
    """Shape compute_metrics expects."""
    speaker: str
    text: str
    audio_ms: Optional[int] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

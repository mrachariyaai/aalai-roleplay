"""Deterministic conversation analytics computed from the transcript (no LLM needed)."""
from __future__ import annotations

import re
from typing import Any, Iterable

FILLERS = [
    "um", "umm", "uh", "uhh", "er", "hmm", "like", "basically", "actually", "you know",
    "i mean", "sort of", "kind of", "literally", "so yeah",
    # common Hinglish / Indian-language fillers (romanised + Devanagari)
    "matlab", "achha", "haan toh", "woh", "मतलब", "वो", "अच्छा",
]
_WORD = re.compile(r"\w+", re.UNICODE)


def _count_fillers(text: str) -> dict[str, int]:
    low = f" {text.lower()} "
    found: dict[str, int] = {}
    for f in FILLERS:
        n = len(re.findall(rf"(?<!\w){re.escape(f)}(?!\w)", low))
        if n:
            found[f] = n
    return found


def compute_metrics(turns: Iterable[Any]) -> dict[str, Any]:
    """Talk ratio, pace, filler words, questions asked, longest monologue, etc."""
    turns = list(turns)
    learner = [t for t in turns if t.speaker == "learner"]
    persona = [t for t in turns if t.speaker == "persona"]
    lw = sum(len(_WORD.findall(t.text)) for t in learner)
    pw = sum(len(_WORD.findall(t.text)) for t in persona)
    fillers: dict[str, int] = {}
    for t in learner:
        for k, v in _count_fillers(t.text).items():
            fillers[k] = fillers.get(k, 0) + v
    questions = sum(t.text.count("?") for t in learner)
    spoken_ms = sum(t.audio_ms or 0 for t in learner)
    spoken_words = sum(len(_WORD.findall(t.text)) for t in learner if t.audio_ms)
    wpm = round(spoken_words / (spoken_ms / 60000), 1) if spoken_ms > 3000 else None
    longest = max((len(_WORD.findall(t.text)) for t in learner), default=0)
    total = lw + pw
    return {
        "learner_turns": len(learner),
        "persona_turns": len(persona),
        "learner_words": lw,
        "persona_words": pw,
        "talk_ratio": round(lw / total * 100, 1) if total else 0.0,  # % of words spoken by learner
        "questions_asked": questions,
        "filler_words": fillers,
        "filler_count": sum(fillers.values()),
        "words_per_minute": wpm,
        "longest_monologue_words": longest,
        "avg_words_per_turn": round(lw / len(learner), 1) if learner else 0.0,
    }

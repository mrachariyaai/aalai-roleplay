"""Deterministic conversation analytics computed from the transcript (no LLM needed). Script-agnostic:
works for English, Indic scripts and code-mixed (e.g. Hinglish) speech."""
from __future__ import annotations

import string
import unicodedata
from typing import Any, Iterable

# Filler words/phrases by language (lower-cased tokens). Only unambiguous fillers are listed, to avoid
# counting real words (e.g. Hindi "वो" = "that") as fillers.
FILLERS: dict[str, list[str]] = {
    "en": ["um", "umm", "uh", "uhh", "er", "erm", "hmm", "like", "basically", "actually", "literally",
           "you know", "i mean", "sort of", "kind of", "so yeah"],
    "hi": ["मतलब", "यानी", "है ना", "क्या कहते हैं", "matlab", "yaani", "haan toh", "kya kehte hain"],
    "bn": ["মানে", "আসলে", "mane"],
    "ta": ["அதாவது", "வந்து", "athavathu"],
    "te": ["అంటే", "ఏంటంటే", "ante"],
    "kn": ["ಅಂದ್ರೆ", "andre"],
    "ml": ["അതായത്", "athayathu"],
    "mr": ["म्हणजे", "बरं का", "mhanje"],
    "gu": ["એટલે કે", "etle ke"],
    "pa": ["ਮਤਲਬ", "matlab"],
    "od": ["ମାନେ", "mane"],
}
_PUNCT = set(string.punctuation) | {"।", "॥", "“", "”", "‘", "’", "…", "—", "–", "?", "¿", "۔", "؟"}


def tokens(text: str) -> list[str]:
    """Whitespace tokens with surrounding punctuation stripped; keeps Indic vowel signs intact."""
    out = []
    for raw in text.split():
        t = "".join(ch for ch in raw if ch not in _PUNCT).lower()
        if any(unicodedata.category(ch)[0] in "LN" for ch in t):
            out.append(t)
    return out


def word_count(text: str) -> int:
    """Number of spoken words in any script."""
    return len(tokens(text))


def filler_list(language: str) -> list[tuple[str, ...]]:
    """English fillers (common in code-mixed speech) plus the session language's fillers, as token tuples."""
    lang = (language or "en").split("-")[0]
    phrases = FILLERS["en"] + (FILLERS.get(lang, []) if lang != "en" else [])
    return [tuple(tokens(p)) for p in phrases]


def count_fillers(text: str, language: str = "en-IN") -> dict[str, int]:
    """Count filler words/phrases on token boundaries."""
    toks = tokens(text)
    found: dict[str, int] = {}
    for phrase in filler_list(language):
        n = len(phrase)
        hits = sum(1 for i in range(len(toks) - n + 1) if tuple(toks[i:i + n]) == phrase)
        if hits:
            found[" ".join(phrase)] = hits
    return found


def compute_metrics(turns: Iterable[Any], language: str = "en-IN") -> dict[str, Any]:
    """Talk ratio, pace, filler words, questions asked, longest monologue, interruptions."""
    turns = list(turns)
    learner = [t for t in turns if t.speaker == "learner"]
    persona = [t for t in turns if t.speaker == "persona"]
    lw = sum(word_count(t.text) for t in learner)
    pw = sum(word_count(t.text) for t in persona)
    fillers: dict[str, int] = {}
    for t in learner:
        for k, v in count_fillers(t.text, language).items():
            fillers[k] = fillers.get(k, 0) + v
    questions = sum(t.text.count("?") + t.text.count("؟") for t in learner)
    spoken_ms = sum(t.audio_ms or 0 for t in learner)
    spoken_words = sum(word_count(t.text) for t in learner if t.audio_ms)
    wpm = round(spoken_words / (spoken_ms / 60000), 1) if spoken_ms > 3000 else None
    longest = max((word_count(t.text) for t in learner), default=0)
    interruptions = sum(1 for t in persona if t.text.rstrip().endswith("—"))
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
        "interruptions": interruptions,
        "language": language,
    }

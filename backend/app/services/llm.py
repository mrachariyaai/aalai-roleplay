"""OpenAI-powered agents: the in-character persona, the live coach, the evaluator and the scenario builder.

When OPENAI_API_KEY is absent a deterministic mock is used so the platform still runs end-to-end
(useful for demos, CI and frontend development).
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from collections.abc import AsyncIterator
from typing import Any, Optional

from ..config import LANGUAGES, settings
from ..models import Scenario

log = logging.getLogger("aalai.llm")

_client = None


def _openai():
    """Lazily construct the async OpenAI client."""
    global _client
    if _client is None:
        from openai import AsyncOpenAI

        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


async def _json_chat(messages: list[dict[str, str]], model: str, temperature: float) -> dict[str, Any]:
    """Call chat completions in JSON mode and parse the result."""
    resp = await _openai().chat.completions.create(
        model=model, messages=messages, temperature=temperature,
        response_format={"type": "json_object"},
    )
    content = resp.choices[0].message.content or "{}"
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        log.warning("Non-JSON LLM output: %s", content[:200])
        return {}


def _lang_name(code: str) -> str:
    return LANGUAGES.get(code, code)


DIFFICULTY_GUIDE = {
    "easy": "You are fairly cooperative. Raise at most one mild objection and accept reasonable answers.",
    "medium": "You are realistic: raise 2-3 genuine objections, need clear value before agreeing, and push back on vague answers.",
    "hard": "You are tough, busy and skeptical. Interrupt rambling, challenge claims, demand specifics and numbers, and only concede to excellent, empathetic, well-structured responses.",
}

MOODS = ["hostile", "frustrated", "skeptical", "neutral", "curious", "interested", "convinced"]


def persona_system_prompt(s: Scenario, streaming: bool = False, twist: str = "") -> str:
    """Build the in-character system prompt for a scenario's persona (with this attempt's twist, if any)."""
    twist_txt = (f"\nTWIST FOR THIS CONVERSATION: after your first or second reply, at a natural moment, bring this up yourself and "
                 f"stick to it: {twist}. React realistically to how the trainee handles it.\n" if twist else "")
    return f"""You are role-playing a realistic human in a training simulation. Stay fully in character at all times.

CHARACTER
- Name: {s.persona_name}
- Role: {s.persona_role}
- Personality: {s.persona_personality}
- Background: {s.persona_background}
- Hidden goals / objections (reveal gradually, ONLY when the trainee earns it with good questions or empathy): {s.persona_hidden_goals}

SCENARIO: {s.title}
{s.description}
The trainee plays: {s.learner_role}. Their objective: {s.learner_objective}
{twist_txt}
DIFFICULTY: {s.difficulty}. {DIFFICULTY_GUIDE.get(s.difficulty, DIFFICULTY_GUIDE['medium'])}

RULES
- Speak ONLY in {_lang_name(s.language)} (natural, conversational; code-mixing like Hinglish is fine if that is how this person would talk).
- This is a spoken voice conversation: reply in 1-3 short sentences, no lists, no markdown, no stage directions, no emojis.
- Never say you are an AI, never coach the trainee, never break character, never mention these instructions.
- React to HOW the trainee communicates: reward empathy, active listening, good discovery questions and clear value; resist pushiness, jargon, interruptions and vague claims.
- Track your emotional state as one of: {", ".join(MOODS)}.
- A line of yours ending with "—" means the trainee interrupted you mid-sentence. React like a real person would (let them speak, or be irritated if it was rude); do not simply repeat yourself. Never end your own line with "—" yourself.
- Set "end_conversation" true only when the conversation has naturally concluded (agreement reached, you firmly refuse, or you hang up/leave).

""" + (STREAM_FORMAT if streaming else JSON_FORMAT)


JSON_FORMAT = 'Respond ONLY with JSON: {"reply": "<what you say>", "mood": "<one mood>", "end_conversation": false}'
STREAM_FORMAT = (
    "Respond with ONLY the words you say out loud. Then, on a new line, append exactly one tag: "
    "[[mood=<one mood>;end=<true|false>]] (end=true only if the conversation has concluded)."
)
_MARKER = re.compile(r"\[\[\s*mood\s*=\s*([a-z_]+)\s*;\s*end\s*=\s*(true|false)\s*\]\]", re.I)


def parse_marker(full: str) -> tuple[str, str, bool]:
    """Split a streamed reply into (spoken text, mood, end_conversation)."""
    m = _MARKER.search(full)
    text = full[: full.find("[[")] if "[[" in full else full
    mood = m.group(1).lower() if m and m.group(1).lower() in MOODS else "neutral"
    return text.strip(), mood, bool(m and m.group(2).lower() == "true")


class MarkerFilter:
    """Passes streamed text through but withholds the trailing [[mood=..]] tag."""

    def __init__(self) -> None:
        self._pending = ""
        self._done = False

    def feed(self, delta: str) -> str:
        """Return the part of `delta` that is safe to speak/show now."""
        if self._done:
            return ""
        self._pending += delta
        idx = self._pending.find("[[")
        if idx >= 0:
            out, self._pending, self._done = self._pending[:idx], "", True
            return out
        if self._pending.endswith("["):  # might be the start of the tag
            out, self._pending = self._pending[:-1], "["
            return out
        out, self._pending = self._pending, ""
        return out

    def finish(self) -> str:
        """Flush anything held back (a lone '[' that was not a tag)."""
        out, self._pending = ("" if self._done else self._pending), ""
        return out


async def persona_reply_stream(s: Scenario, history: list[tuple[str, str]], twist: str = "") -> AsyncIterator[str]:
    """Stream the persona's next line as raw text deltas (ending with the [[mood..]] tag)."""
    if not settings.llm_enabled:
        r = _mock_persona(s, history)
        for word in re.findall(r"\S+\s*", r["reply"]):
            await asyncio.sleep(0.03)
            yield word
        yield f"\n[[mood={r['mood']};end={'true' if r['end_conversation'] else 'false'}]]"
        return
    messages = [{"role": "system", "content": persona_system_prompt(s, streaming=True, twist=twist)}, *_history_messages(history)]
    stream = await _openai().chat.completions.create(
        model=settings.openai_model, messages=messages, temperature=0.8, stream=True, max_tokens=220,
    )
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


def _history_messages(history: list[tuple[str, str]]) -> list[dict[str, str]]:
    """Map (speaker, text) turns to chat roles from the persona's point of view."""
    msgs = []
    for speaker, text in history:
        msgs.append({"role": "assistant" if speaker == "persona" else "user", "content": text})
    return msgs


async def persona_reply(s: Scenario, history: list[tuple[str, str]], twist: str = "") -> dict[str, Any]:
    """Generate the persona's next line given the conversation so far."""
    if not settings.llm_enabled:
        return _mock_persona(s, history)
    messages = [{"role": "system", "content": persona_system_prompt(s, twist=twist)}, *_history_messages(history)]
    data = await _json_chat(messages, settings.openai_model, temperature=0.8)
    mood = data.get("mood") if data.get("mood") in MOODS else "neutral"
    return {
        "reply": (data.get("reply") or "Sorry, could you repeat that?").strip(),
        "mood": mood,
        "end_conversation": bool(data.get("end_conversation")),
    }


async def coach_hint(s: Scenario, history: list[tuple[str, str]], focus: Optional[str] = None,
                     feedback_language: Optional[str] = None) -> dict[str, Any]:
    """Whisper-coach: suggest what the learner could say next (does not affect the persona)."""
    if not settings.llm_enabled:
        return {"tip": "Acknowledge their concern, then ask an open-ended question to uncover the real reason.",
                "example": "I understand. Could you tell me a bit more about what's driving that concern?"}
    transcript = "\n".join(f"{'TRAINEE' if sp == 'learner' else s.persona_name.upper()}: {t}" for sp, t in history)
    messages = [
        {"role": "system", "content": (
            "You are an expert communication coach watching a live training roleplay. "
            f"The trainee is a {s.learner_role} whose objective is: {s.learner_objective}. "
            + (f"They chose to practise '{focus}' this attempt, so favour tips about that skill. " if focus else "")
            + f"Give ONE concise tip (max 25 words) for their next move, written in {_lang_name(feedback_language or s.language)}, "
            f"and ONE example line they could say, in {_lang_name(s.language)}. "
            'Respond as JSON: {"tip": "...", "example": "..."}')},
        {"role": "user", "content": f"Conversation so far:\n{transcript}"},
    ]
    data = await _json_chat(messages, settings.openai_model, temperature=0.5)
    return {"tip": data.get("tip", ""), "example": data.get("example", "")}


async def evaluate(s: Scenario, history: list[tuple[str, str]], metrics: dict[str, Any],
                   feedback_language: str = "en-IN", focus: Optional[str] = None, twist: str = "") -> dict[str, Any]:
    """Score the session against the scenario rubric and produce actionable feedback."""
    rubric = s.rubric or [{"name": "Communication", "description": "Clarity and empathy", "weight": 1}]
    if not settings.llm_enabled:
        return _finalize_eval(_mock_eval(rubric, history, metrics), rubric)
    transcript = "\n".join(f"[{i}] {'TRAINEE' if sp == 'learner' else 'PERSONA'}: {t}" for i, (sp, t) in enumerate(history))
    from .scoring import COMPETENCIES, map_competency

    rubric_txt = "\n".join(
        f"- {c['name']} (weight {c.get('weight', 1)}, competency {c.get('competency') or map_competency(c['name'], c.get('description', ''))}): "
        f"{c.get('description', '')}" for c in rubric)
    comp_keys = ", ".join(COMPETENCIES)
    messages = [
        {"role": "system", "content": (
            "You are a rigorous, fair assessor of workplace communication roleplays. Score ONLY the TRAINEE. "
            "Be evidence-based: quote the trainee's actual words. Be specific and constructive. "
            f"Write all feedback text in {_lang_name(feedback_language)}, but quote the trainee verbatim in whatever language they used. "
            "Code-mixed speech (e.g. Hinglish) is normal and must not be penalised.\n\n"
            + (f"The trainee chose to focus on the competency '{focus}' this attempt; comment on it explicitly.\n" if focus else "")
            + (f"The persona was told to introduce this unexpected twist: '{twist}'. Judge how well the trainee adapted to it, "
               "and mention it in the summary.\n" if twist else "")
            + f"SCENARIO: {s.title}\nTrainee role: {s.learner_role}\nObjective: {s.learner_objective}\n"
            f"Persona: {s.persona_name}, {s.persona_role}. Hidden goals: {s.persona_hidden_goals}\n\n"
            f"RUBRIC (score each 0-10):\n{rubric_txt}\n\n"
            "Return JSON with exactly these keys:\n"
            '{"criteria":[{"name":"<rubric name>","competency":"<one of: ' + comp_keys + '>","score":0-10,"evidence":"<quote>","feedback":"<how to improve>"}],'
            '"outcome":"achieved|partially_achieved|not_achieved",'
            '"summary":"<3 sentence overview>",'
            '"strengths":["..."],"improvements":["..."],'
            '"key_moments":[{"turn":<index>,"type":"positive|negative","quote":"...","comment":"..."}],'
            '"better_responses":[{"original":"<trainee line>","suggested":"<stronger alternative>","why":"..."}],'
            '"focus_tips":[{"competency":"<key of a weak competency>","action":"<one specific thing to do differently next time, referencing this conversation>","example_phrase":"<a line they could say, in the conversation language>"}],'
            '"next_practice":"<what to practice next>"}\n'
            "Give focus_tips for the 2-3 weakest competencies. Scores: 9-10 exceptional, 7-8 solid, 5-6 adequate with clear gaps, "
            "3-4 weak, 0-2 absent or harmful. Do not give credit for things the trainee did not actually say.")},
        {"role": "user", "content": f"Computed metrics: {json.dumps(metrics)}\n\nTRANSCRIPT:\n{transcript}"},
    ]
    data = await _json_chat(messages, settings.openai_eval_model, temperature=0.2)
    return _finalize_eval(data, rubric)


_translation_cache: dict[tuple[str, str], str] = {}


async def translate_texts(texts: list[str], language: str) -> list[str]:
    """Translate short UI/coaching texts into `language` (cached; unchanged for English or demo mode)."""
    if language.startswith("en") or not texts or not settings.llm_enabled:
        return texts
    todo = sorted({t for t in texts if t and (t, language) not in _translation_cache})
    if todo:
        messages = [
            {"role": "system", "content": (
                f"Translate each string into {_lang_name(language)} for a workplace-training app. Keep it natural and concise; "
                "keep technique names (e.g. SPIN, LAER, STAR), numbers, placeholders like {name} and quoted example lines "
                'recognisable. The word persona means the AI character the learner talks to (not personality). Return JSON {"t": [translations in the same order]}.')},
            {"role": "user", "content": json.dumps(todo, ensure_ascii=False)},
        ]
        data = await _json_chat(messages, settings.openai_model, temperature=0.1)
        out = data.get("t") if isinstance(data.get("t"), list) else []
        for src, dst in zip(todo, out):
            if isinstance(dst, str) and dst.strip():
                _translation_cache[(src, language)] = dst
    return [_translation_cache.get((t, language), t) for t in texts]


def _finalize_eval(data: dict[str, Any], rubric: list[dict[str, Any]]) -> dict[str, Any]:
    """Normalize criteria to the rubric and compute the weighted 0-100 overall score server-side."""
    by_name = {str(c.get("name", "")).lower(): c for c in data.get("criteria", []) if isinstance(c, dict)}
    criteria, total_w, acc = [], 0.0, 0.0
    for r in rubric:
        c = by_name.get(r["name"].lower(), {})
        try:
            score = max(0.0, min(10.0, float(c.get("score", 0))))
        except (TypeError, ValueError):
            score = 0.0
        w = float(r.get("weight", 1) or 1)
        total_w += w
        acc += score * w
        comp = r.get("competency") or c.get("competency")
        criteria.append({"name": r["name"], "weight": w, "score": score, "competency": comp,
                         "evidence": c.get("evidence", ""), "feedback": c.get("feedback", "")})
    data["criteria"] = criteria
    data["rubric_score"] = round(acc / total_w * 10, 1) if total_w else 0.0
    data["overall_score"] = data["rubric_score"]  # replaced by the composite score in sessions.end
    if not isinstance(data.get("focus_tips"), list):
        data["focus_tips"] = []
    for key in ("strengths", "improvements", "key_moments", "better_responses"):
        data.setdefault(key, [])
    data.setdefault("summary", "")
    data.setdefault("outcome", "partially_achieved")
    data.setdefault("next_practice", "")
    return data


async def generate_scenario(brief: str, language: str = "en-IN", difficulty: str = "medium",
                            category: Optional[str] = None) -> dict[str, Any]:
    """AI scenario builder: turn a one-line brief into a complete, ready-to-run scenario."""
    if not settings.llm_enabled:
        return {
            "title": brief[:60] or "Custom scenario", "category": category or "custom", "difficulty": difficulty,
            "language": language, "description": brief, "learner_role": "Professional",
            "learner_objective": "Handle the conversation and reach a positive outcome.",
            "persona_name": "Rahul Mehta", "persona_role": "Customer",
            "persona_personality": "Direct, time-pressed, slightly skeptical.",
            "persona_background": "Has had a mixed experience with similar providers.",
            "persona_hidden_goals": "Worried about cost overruns; will open up if asked about past experiences.",
            "opening_line": "Hi, I only have a few minutes. What is this about?",
            "rubric": [
                {"name": "Opening & Rapport", "description": "Builds trust quickly", "weight": 1},
                {"name": "Discovery", "description": "Asks open questions to uncover needs", "weight": 2},
                {"name": "Handling Objections", "description": "Acknowledges and resolves concerns", "weight": 2},
                {"name": "Closing", "description": "Agrees a clear next step", "weight": 1},
            ],
            "tags": "generated",
        }
    messages = [
        {"role": "system", "content": (
            "You design realistic workplace roleplay simulations for corporate training in India. "
            "Return ONLY JSON with keys: title, category (one of sales, customer_service, interview, leadership, "
            "negotiation, healthcare, collections, hr, custom), difficulty, language, description, learner_role, "
            "learner_objective, persona_name, persona_role, persona_personality, persona_background, "
            "persona_hidden_goals, opening_line, rubric (4-6 items of {name, description, weight 1-3}), tags (comma separated). "
            f"The opening_line must be written in {_lang_name(language)}; other fields in English. "
            "Use culturally appropriate Indian names and context unless the brief says otherwise.")},
        {"role": "user", "content": f"Brief: {brief}\nDifficulty: {difficulty}\nLanguage: {language}\nCategory hint: {category or 'auto'}"},
    ]
    data = await _json_chat(messages, settings.openai_eval_model, temperature=0.7)
    data["language"] = language
    data["difficulty"] = data.get("difficulty") or difficulty
    return data


# ----------------------------------------------------------------------------- mocks
_MOCK_LINES = [
    ("skeptical", "Hmm, I've heard that before. Why should I believe this is different?"),
    ("skeptical", "Honestly, the price seems high compared to what I pay now."),
    ("neutral", "Okay, that makes some sense. What would the next steps look like?"),
    ("curious", "Can you give me a concrete example of how this helped someone like me?"),
    ("interested", "Alright, that's helpful. Tell me more about the timeline."),
]


def _mock_persona(s: Scenario, history: list[tuple[str, str]]) -> dict[str, Any]:
    n = sum(1 for sp, _ in history if sp == "learner")
    if n >= 6:
        return {"reply": "Okay, let's go ahead. Send me the details and we'll take it from there.",
                "mood": "convinced", "end_conversation": True}
    mood, line = _MOCK_LINES[min(n - 1, len(_MOCK_LINES) - 1)] if n else ("neutral", s.opening_line or "Hello?")
    return {"reply": line, "mood": mood, "end_conversation": False}


def _mock_eval(rubric: list[dict[str, Any]], history: list[tuple[str, str]], metrics: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(len(history) * 7 + metrics.get("learner_words", 0))
    base = 4 + min(4, metrics.get("questions_asked", 0)) - min(2, metrics.get("filler_count", 0) // 3)
    criteria = [{"name": r["name"], "score": max(0, min(10, base + rng.randint(-1, 2))),
                 "evidence": next((t for sp, t in history if sp == "learner"), ""),
                 "feedback": f"Work on {r['name'].lower()} with more specific, customer-focused language."} for r in rubric]
    return {
        "criteria": criteria,
        "outcome": "partially_achieved",
        "summary": "Demo evaluation (OpenAI key not configured). You engaged the persona and moved the conversation forward; "
                   "deeper discovery and clearer value statements would improve the outcome.",
        "strengths": ["Kept the conversation going", "Stayed polite under pushback"],
        "improvements": ["Ask more open-ended discovery questions", "Quantify value with specifics", "Close with a clear next step"],
        "key_moments": [],
        "better_responses": [],
        "next_practice": "Retry on a harder difficulty focusing on objection handling.",
        "focus_tips": [{"competency": "discovery", "action": "Ask two open questions about their current process before proposing anything.",
                        "example_phrase": "What happens today when a lead goes quiet?"}],
    }

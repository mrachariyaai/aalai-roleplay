"""AALAI scoring system v2: composite score, competency framework, proficiency levels and improvement plans.

Overall score (0-100) =
    60% Content   — the AI evaluator's weighted rubric score (what you said)
  + 25% Delivery  — deterministic, from the transcript (how you said it)
  + 15% Outcome   — whether the scenario objective was achieved
  - adjustments   — coach hints used, too-short conversations (capped), all listed transparently.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

WEIGHTS = {"content": 0.60, "delivery": 0.25, "outcome": 0.15}
OUTCOME_POINTS = {"achieved": 100, "partially_achieved": 60, "not_achieved": 20}
HINT_PENALTY, HINT_PENALTY_MAX = 2, 6
MIN_TURNS_FOR_FULL_SCORE, SHORT_CAP = 3, 50
DEFAULT_PASS_MARK = 70

LEVELS = [(90, "Expert"), (75, "Advanced"), (60, "Proficient"), (40, "Developing"), (0, "Beginner")]

# --------------------------------------------------------------------------- competency framework
COMPETENCIES: dict[str, dict[str, Any]] = {
    "rapport": {
        "label": "Opening & Rapport",
        "description": "Earns attention and trust in the first moments.",
        "keywords": ["open", "rapport", "hook", "greet", "trust", "warm", "first impression"],
        "techniques": [
            {"name": "Name · Reason · Permission", "how": "Say who you are, why you're calling them specifically, and ask for a moment: \"Could I take 30 seconds to explain why I called?\""},
            {"name": "Mirror their language", "how": "Reuse one or two of their own words and match their pace and formality."},
        ],
        "drill": "Write three 15-second openers for this persona that mention something specific to them, and say each out loud.",
    },
    "discovery": {
        "label": "Discovery & Questioning",
        "description": "Uncovers needs, pain points and the real story with open questions.",
        "keywords": ["discover", "question", "needs", "probe", "root cause", "curios", "understand", "analysis"],
        "techniques": [
            {"name": "SPIN questions", "how": "Move from Situation → Problem → Implication (\"What does that cost you?\") → Need-payoff (\"How would it help if…?\")."},
            {"name": "TED prompts", "how": "Start questions with Tell me…, Explain…, Describe… to get long, honest answers."},
            {"name": "Layer twice", "how": "After every answer ask one follow-up before moving on: \"What makes that important?\""},
        ],
        "drill": "Retry and ask at least three open questions before you pitch or propose anything.",
    },
    "listening": {
        "label": "Active Listening & Empathy",
        "description": "Acknowledges feelings, reflects back and makes the other person feel heard.",
        "keywords": ["empath", "listen", "acknowledg", "safety", "feeling", "validat", "reassur"],
        "techniques": [
            {"name": "Label the emotion", "how": "\"It sounds like this has been really frustrating.\" — then pause."},
            {"name": "Summarise before you respond", "how": "\"So if I've got this right, … — is that fair?\""},
        ],
        "drill": "In your next attempt, start every reply to a concern with an acknowledgement or a summary, before any answer.",
    },
    "value": {
        "label": "Clarity & Value",
        "description": "Explains clearly and links what you offer to what they care about.",
        "keywords": ["value", "clarity", "clear", "explain", "articulat", "product", "structure", "star", "impact",
                     "metric", "framing", "suitab", "jargon", "teach", "specific feedback", "sbi", "anchor", "prepar"],
        "techniques": [
            {"name": "Feature → Benefit → Proof", "how": "\"It sends automatic reminders (feature), so no lead goes cold (benefit) — one client recovered 12 deals last quarter (proof).\""},
            {"name": "PREP / STAR structure", "how": "Point, Reason, Example, Point — or Situation, Task, Action, Result for stories. Quantify the result."},
        ],
        "drill": "Rewrite your main pitch or answer in under 40 words using Feature → Benefit → Proof, tied to a pain they mentioned.",
    },
    "objections": {
        "label": "Objection Handling",
        "description": "Treats concerns as information and resolves them without arguing.",
        "keywords": ["objection", "concern", "pushback", "resolv", "problem solving", "de-escalat", "fear", "creative option"],
        "techniques": [
            {"name": "LAER", "how": "Listen fully, Acknowledge, Explore (\"What's behind that?\"), then Respond."},
            {"name": "Feel · Felt · Found", "how": "\"I understand how you feel; others felt the same; what they found was…\""},
            {"name": "Isolate", "how": "\"Apart from the price, is there anything else holding you back?\""},
        ],
        "drill": "List the persona's top two objections and script an Acknowledge + Explore question for each, then retry.",
    },
    "closing": {
        "label": "Closing & Next Steps",
        "description": "Secures a clear, specific commitment or plan.",
        "keywords": ["clos", "next step", "commit", "action plan", "outcome", "agree", "safety-net", "follow-up", "promise"],
        "techniques": [
            {"name": "Specific proposal", "how": "Offer two concrete options: \"Does Thursday 4pm or Friday 11am work better?\""},
            {"name": "Summarise & confirm", "how": "Recap what was agreed, who does what and by when, then ask \"Did I miss anything?\""},
        ],
        "drill": "End your next attempt with a specific date/time or action and a recap of what was agreed.",
    },
    "professionalism": {
        "label": "Professionalism & Compliance",
        "description": "Stays respectful, owns the situation and follows required guidelines.",
        "keywords": ["complian", "professional", "tone", "respect", "ownership", "self-aware", "fair-practice", "relationship", "firm"],
        "techniques": [
            {"name": "Own it", "how": "Say \"I will…\" rather than \"they should…\"; never blame other teams to the customer."},
            {"name": "Calm and firm", "how": "Lower your pace when tension rises; state boundaries without threats."},
        ],
        "drill": "Review your transcript for blame, jargon or pressure language and rephrase each instance.",
    },
    "delivery": {
        "label": "Delivery & Fluency",
        "description": "Balanced talk time, concise turns, steady pace and few filler words.",
        "keywords": ["communication", "concise", "confident", "fluency", "rambling"],
        "techniques": [
            {"name": "Pause, don't fill", "how": "Replace \"um / basically / matlab\" with a one-second silent pause."},
            {"name": "Ask more than you tell", "how": "Keep turns under ~60 words and end many of them with a question."},
        ],
        "drill": "Retry using Live voice and aim for zero filler words and no turn longer than four sentences.",
    },
}

# Delivery targets by scenario category: ideal % of words spoken by the learner.
TALK_RATIO_TARGETS = {
    "sales": (35, 55), "customer_service": (35, 55), "negotiation": (40, 60), "interview": (55, 75),
    "leadership": (30, 50), "hr": (30, 50), "healthcare": (45, 65), "collections": (40, 60), "custom": (35, 60),
}
QUESTION_RATE_TARGET = {"interview": 0.15}  # questions per learner turn; default below
DEFAULT_QUESTION_RATE = 0.4


def level_for(score: Optional[float]) -> str:
    """Proficiency level for a 0-100 score."""
    if score is None:
        return "Not assessed"
    return next(name for floor, name in LEVELS if score >= floor)


def map_competency(name: str, description: str = "") -> str:
    """Best-effort mapping of a rubric criterion onto the competency framework."""
    text = f"{name} {description}".lower()
    for key in ("objections", "closing", "listening", "discovery", "rapport", "professionalism", "value", "delivery"):
        if any(k in text for k in COMPETENCIES[key]["keywords"]):
            return key
    return "value"


def _band(value: float, good: tuple[float, float], ok: tuple[float, float]) -> int:
    if good[0] <= value <= good[1]:
        return 10
    if ok[0] <= value <= ok[1]:
        return 7
    return 4


# --------------------------------------------------------------------------- delivery
def score_delivery(metrics: dict[str, Any], category: str) -> dict[str, Any]:
    """Score how the learner spoke (0-100) from transcript metrics, with a target and tip per component."""
    comps: list[dict[str, Any]] = []
    lo, hi = TALK_RATIO_TARGETS.get(category, TALK_RATIO_TARGETS["custom"])
    tr = metrics.get("talk_ratio", 0)
    comps.append({"key": "talk_ratio", "name": "Talk balance", "value": f"{tr}%", "target": f"{lo}–{hi}%",
                  "score": _band(tr, (lo, hi), (lo - 10, hi + 10)),
                  "tip": "Talk less and ask more." if tr > hi else "Contribute more: explain, propose, lead." if tr < lo else "Good balance."})

    turns = max(1, metrics.get("learner_turns", 0))
    rate = metrics.get("questions_asked", 0) / turns
    target = QUESTION_RATE_TARGET.get(category, DEFAULT_QUESTION_RATE)
    comps.append({"key": "questions", "name": "Questions asked", "value": f"{metrics.get('questions_asked', 0)} in {turns} turns",
                  "target": f"≥ {target:.2f} per turn", "score": 10 if rate >= target else 7 if rate >= target / 2 else 4,
                  "tip": "Good use of questions." if rate >= target else "End more of your turns with an open question."})

    words = max(1, metrics.get("learner_words", 0))
    per100 = metrics.get("filler_count", 0) / words * 100
    comps.append({"key": "fillers", "name": "Filler words", "value": f"{per100:.1f} per 100 words", "target": "≤ 2 per 100 words",
                  "score": 10 if per100 <= 2 else 7 if per100 <= 5 else 4 if per100 <= 8 else 2,
                  "tip": "Clean, confident speech." if per100 <= 2 else "Replace fillers with a short silent pause."})

    mono = metrics.get("longest_monologue_words", 0)
    comps.append({"key": "monologue", "name": "Longest turn", "value": f"{mono} words", "target": "≤ 60 words",
                  "score": 10 if mono <= 60 else 7 if mono <= 100 else 4 if mono <= 150 else 2,
                  "tip": "Concise turns." if mono <= 60 else "Break long explanations up and check in with a question."})

    wpm = metrics.get("words_per_minute")
    if wpm:
        comps.append({"key": "pace", "name": "Speaking pace", "value": f"{wpm} wpm", "target": "120–165 wpm",
                      "score": _band(wpm, (120, 165), (100, 185)),
                      "tip": "Comfortable pace." if 120 <= wpm <= 165 else "Slow down slightly." if wpm > 165 else "Pick up the pace a little."})

    cuts = metrics.get("interruptions", 0)
    comps.append({"key": "turn_taking", "name": "Interruptions", "value": f"{cuts} times", "target": "≤ 1",
                  "score": 10 if cuts <= 1 else 7 if cuts == 2 else 4,
                  "tip": "Let them finish." if cuts > 1 else "Good turn-taking."})

    score = round(sum(c["score"] for c in comps) / len(comps) * 10, 1)
    return {"score": score, "components": comps}


# --------------------------------------------------------------------------- composite
def composite(evaluation: dict[str, Any], delivery: dict[str, Any], metrics: dict[str, Any],
              pass_mark: int = DEFAULT_PASS_MARK) -> dict[str, Any]:
    """Combine content, delivery and outcome into the overall score, applying transparent adjustments."""
    content = float(evaluation.get("rubric_score", evaluation.get("overall_score", 0)) or 0)
    outcome_key = evaluation.get("outcome", "partially_achieved")
    outcome = OUTCOME_POINTS.get(outcome_key, 60)
    raw = WEIGHTS["content"] * content + WEIGHTS["delivery"] * delivery["score"] + WEIGHTS["outcome"] * outcome
    adjustments: list[dict[str, Any]] = []
    hints = int(metrics.get("hints_used", 0) or 0)
    if hints:
        pen = min(HINT_PENALTY_MAX, hints * HINT_PENALTY)
        adjustments.append({"reason": f"{hints} coach hint{'s' if hints > 1 else ''} used", "points": -pen})
        raw -= pen
    if metrics.get("learner_turns", 0) < MIN_TURNS_FOR_FULL_SCORE and raw > SHORT_CAP:
        adjustments.append({"reason": f"Conversation too short to fully assess (< {MIN_TURNS_FOR_FULL_SCORE} turns), capped at {SHORT_CAP}",
                            "points": round(SHORT_CAP - raw, 1)})
        raw = SHORT_CAP
    overall = round(max(0.0, min(100.0, raw)), 1)
    return {
        "version": 2, "overall": overall, "level": level_for(overall), "passed": overall >= pass_mark, "pass_mark": pass_mark,
        "weights": WEIGHTS,
        "breakdown": {"content": round(content, 1), "delivery": delivery["score"], "outcome": outcome},
        "outcome": outcome_key, "adjustments": adjustments,
    }


def competency_scores(evaluation: dict[str, Any], delivery_score: Optional[float] = None) -> dict[str, float]:
    """Per-competency 0-100 scores for one session (rubric criteria + delivery)."""
    acc: dict[str, list[tuple[float, float]]] = {}
    for c in evaluation.get("criteria", []):
        key = c.get("competency") if c.get("competency") in COMPETENCIES else map_competency(c.get("name", ""))
        acc.setdefault(key, []).append((float(c.get("score", 0)) * 10, float(c.get("weight", 1) or 1)))
    out = {k: round(sum(s * w for s, w in v) / sum(w for _, w in v), 1) for k, v in acc.items()}
    if delivery_score is None:
        delivery_score = (evaluation.get("scoring") or {}).get("breakdown", {}).get("delivery")
    if delivery_score is not None:
        out["delivery"] = round((out["delivery"] + delivery_score) / 2, 1) if "delivery" in out else delivery_score
    return out


# --------------------------------------------------------------------------- improvement plan
def improvement_plan(evaluation: dict[str, Any], delivery: dict[str, Any], scenario_id: str,
                     library: Iterable[Any], passed_ids: set[str], focus: Optional[str] = None,
                     limit: int = 3) -> list[dict[str, Any]]:
    """Rank the biggest skill gaps and turn each into a concrete, actionable plan."""
    gaps: dict[str, dict[str, Any]] = {}
    total_w = sum(float(c.get("weight", 1) or 1) for c in evaluation.get("criteria", [])) or 1
    for c in evaluation.get("criteria", []):
        key = c.get("competency") if c.get("competency") in COMPETENCIES else map_competency(c.get("name", ""))
        w = float(c.get("weight", 1) or 1)
        g = gaps.setdefault(key, {"priority": 0.0, "criteria": []})
        g["priority"] += (10 - float(c.get("score", 0))) * w / total_w * 10
        g["criteria"].append(c)
    weak_delivery = [d for d in delivery["components"] if d["score"] < 7]
    if weak_delivery:
        g = gaps.setdefault("delivery", {"priority": 0.0, "criteria": []})
        g["priority"] += sum(10 - d["score"] for d in weak_delivery) * 1.5
        g["delivery"] = weak_delivery
    if focus in gaps:
        gaps[focus]["priority"] += 5  # what the learner chose to work on stays visible

    tips = {t.get("competency"): t for t in evaluation.get("focus_tips", []) if isinstance(t, dict)}
    library = list(library)
    plan = []
    for key, g in sorted(gaps.items(), key=lambda kv: kv[1]["priority"], reverse=True):
        crits = g["criteria"]
        # 0–100 like every other score shown to learners (criteria are 0–10)
        avg = round(sum(float(c.get("score", 0)) for c in crits) / len(crits) * 10, 1) if crits else None
        if avg is None and key == "delivery":
            avg = delivery.get("score")
        if avg is not None and avg >= 80 and not g.get("delivery"):
            continue  # not a gap
        comp = COMPETENCIES[key]
        worst = min(crits, key=lambda c: float(c.get("score", 0))) if crits else None
        tip = tips.get(key, {})
        recs = [s for s in library if s.id != scenario_id and key in {
            r.get("competency") if r.get("competency") in COMPETENCIES else map_competency(r.get("name", ""), r.get("description", ""))
            for r in s.rubric}]
        recs.sort(key=lambda s: (s.id in passed_ids, {"easy": 0, "medium": 1, "hard": 2}.get(s.difficulty, 1)))
        plan.append({
            "competency": key, "label": comp["label"], "priority": round(g["priority"], 1),
            "score": avg, "is_focus": key == focus,
            "what_happened": (worst or {}).get("feedback") or "; ".join(d["tip"] for d in g.get("delivery", [])),
            "evidence": (worst or {}).get("evidence", ""),
            "personal_tip": tip.get("action", ""),
            "example_phrase": tip.get("example_phrase", ""),
            "technique": dict(comp["techniques"][0]),
            "more_techniques": [dict(t) for t in comp["techniques"][1:]],
            "drill": comp["drill"],
            "delivery_issues": [{"name": d["name"], "value": d["value"], "target": d["target"]} for d in g.get("delivery", [])],
            "practice": {"retry_scenario_id": scenario_id,
                         "recommended": [{"id": s.id, "title": s.title, "difficulty": s.difficulty} for s in recs[:2]]},
        })
        if len(plan) >= limit:
            break
    return plan


def compare(current: dict[str, Any], previous: Optional[dict[str, Any]], prev_score: Optional[float]) -> Optional[dict[str, Any]]:
    """Deltas vs the learner's previous attempt at the same scenario."""
    if not previous:
        return None
    prev_c = {c["name"]: float(c.get("score", 0)) for c in previous.get("criteria", [])}
    crit = [{"name": c["name"], "delta": round(float(c.get("score", 0)) - prev_c[c["name"]], 1)}
            for c in current.get("criteria", []) if c["name"] in prev_c]
    pb = (previous.get("scoring") or {}).get("breakdown", {})
    cb = current["scoring"]["breakdown"]
    return {
        "previous_score": prev_score,
        "overall_delta": round(current["scoring"]["overall"] - (prev_score or 0), 1),
        "breakdown_delta": {k: round(cb[k] - pb[k], 1) for k in cb if k in pb},
        "criteria_delta": crit,
    }


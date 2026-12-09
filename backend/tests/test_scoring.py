"""Scoring system v2 and multilingual metrics."""
from types import SimpleNamespace as NS

from app.services import scoring
from app.services.metrics import compute_metrics, count_fillers, word_count


def T(speaker, text, audio_ms=None):
    return NS(speaker=speaker, text=text, audio_ms=audio_ms)


def test_indic_word_count_keeps_vowel_signs():
    assert word_count("नमस्ते शर्मा जी, आप कैसे हैं?") == 6
    assert word_count("வணக்கம்... யாரு பேசுறீங்க?") == 3
    assert word_count("Hi Priya, matlab basically demo chahiye?") == 6


def test_multilingual_fillers():
    assert count_fillers("Um, basically मतलब हम demo दिखाएँगे, है ना?", "hi-IN") == {"um": 1, "basically": 1, "मतलब": 1, "है ना": 1}
    assert count_fillers("அதாவது நாங்க like உதவுவோம்", "ta-IN") == {"like": 1, "அதாவது": 1}
    assert count_fillers("वो बहुत अच्छा है", "hi-IN") == {}  # real words are not fillers


def test_delivery_scoring_and_targets():
    turns = [T("persona", "Hello?"), T("learner", "Hi! How are you tracking leads today?", 3000),
             T("persona", "Spreadsheets. It's messy."), T("learner", "What happens when one is missed?", 2500)]
    m = compute_metrics(turns)
    d = scoring.score_delivery(m, "sales")
    by = {c["key"]: c for c in d["components"]}
    assert by["questions"]["score"] == 10 and by["fillers"]["score"] == 10 and by["monologue"]["score"] == 10
    assert 0 <= d["score"] <= 100
    long = [T("persona", "Hi"), T("learner", "um " * 20 + "word " * 170)]
    d2 = scoring.score_delivery(compute_metrics(long), "sales")
    by2 = {c["key"]: c for c in d2["components"]}
    assert by2["fillers"]["score"] == 2 and by2["monologue"]["score"] == 2 and d2["score"] < d["score"]


def test_composite_weights_adjustments_and_levels():
    ev = {"rubric_score": 80, "outcome": "achieved"}
    delivery = {"score": 70, "components": []}
    c = scoring.composite(ev, delivery, {"learner_turns": 6, "hints_used": 0})
    assert c["overall"] == round(0.6 * 80 + 0.25 * 70 + 0.15 * 100, 1) == 80.5
    assert c["level"] == "Advanced" and c["passed"]
    c2 = scoring.composite(ev, delivery, {"learner_turns": 6, "hints_used": 5})
    assert c2["overall"] == 74.5 and c2["adjustments"][0]["points"] == -6  # hint penalty capped
    c3 = scoring.composite(ev, delivery, {"learner_turns": 2, "hints_used": 0}, pass_mark=60)
    assert c3["overall"] == 50 and not c3["passed"] and "too short" in c3["adjustments"][0]["reason"]
    assert scoring.level_for(39.9) == "Beginner" and scoring.level_for(90) == "Expert"


def test_competency_mapping_and_profile():
    assert scoring.map_competency("Objection Handling") == "objections"
    assert scoring.map_competency("Close / Next Step") == "closing"
    assert scoring.map_competency("Empathy & Acknowledgement") == "listening"
    assert scoring.map_competency("Structure (STAR)") == "value"
    ev = {"criteria": [{"name": "Discovery", "score": 4, "weight": 2}, {"name": "Rapport", "score": 8, "weight": 1, "competency": "rapport"}]}
    assert scoring.competency_scores(ev, 60) == {"discovery": 40.0, "rapport": 80.0, "delivery": 60}


def test_improvement_plan_ranks_gaps_and_recommends_practice():
    lib = [NS(id="a", title="Cold call", difficulty="hard", rubric=[{"name": "Discovery"}]),
           NS(id="b", title="Bank upsell", difficulty="easy", rubric=[{"name": "Needs Analysis", "description": "Asked about goals"}]),
           NS(id="cur", title="Current", difficulty="medium", rubric=[{"name": "Discovery"}])]
    ev = {"criteria": [
        {"name": "Discovery", "score": 3, "weight": 2, "feedback": "Pitched before asking.", "evidence": "Let me show you"},
        {"name": "Rapport", "score": 9, "weight": 1},
        {"name": "Closing", "score": 6, "weight": 1}],
        "focus_tips": [{"competency": "discovery", "action": "Ask about their follow-up process", "example_phrase": "What happens today when…?"}]}
    delivery = {"score": 80, "components": [{"name": "Filler words", "value": "9 per 100", "target": "≤ 2", "score": 2, "tip": "Pause."}]}
    plan = scoring.improvement_plan(ev, delivery, "cur", lib, passed_ids={"a"}, focus="closing")
    keys = [p["competency"] for p in plan]
    assert keys[0] == "discovery" and "rapport" not in keys and len(plan) == 3
    top = plan[0]
    assert top["personal_tip"].startswith("Ask about") and top["technique"]["name"] == "SPIN questions"
    assert [r["id"] for r in top["practice"]["recommended"]] == ["b", "a"]  # not-yet-passed first, never the current one
    assert any(p["is_focus"] for p in plan) and any(p["delivery_issues"] for p in plan)


def test_compare_with_previous_attempt():
    prev = {"criteria": [{"name": "Discovery", "score": 4}], "scoring": {"breakdown": {"content": 50, "delivery": 60, "outcome": 60}}}
    cur = {"criteria": [{"name": "Discovery", "score": 7}], "scoring": {"overall": 72, "breakdown": {"content": 70, "delivery": 65, "outcome": 100}}}
    c = scoring.compare(cur, prev, 55)
    assert c["overall_delta"] == 17 and c["criteria_delta"] == [{"name": "Discovery", "delta": 3.0}]
    assert c["breakdown_delta"] == {"content": 20, "delivery": 5, "outcome": 40}


def test_plan_scores_are_on_100_scale():
    ev = {"criteria": [{"name": "Discovery", "score": 6, "weight": 1}]}
    plan = scoring.improvement_plan(ev, {"score": 40, "components": [{"name": "Filler words", "value": "9", "target": "≤ 2", "score": 2, "tip": "Pause."}]}, "x", [], set())
    by = {p["competency"]: p for p in plan}
    assert by["discovery"]["score"] == 60.0 and by["delivery"]["score"] == 40

"""Compliance scenarios: mandatory phrases and forbidden claims, checked on what the trainee actually said.

Two layers:
  1. Phrase matching (always on, deterministic): each rule can list phrases. ``*`` on its own stands for a gap of up to
     four words, and a word ending in ``*`` matches any word starting with it ("guarantee* * returns").
  2. An AI auditor (when an OpenAI key is set) that catches paraphrases ("your money is safe, you'll get 12% for sure").
     Its findings only count when the quote it gives can be found in the trainee's own words; otherwise the rule is
     sent for human review instead of failing the learner.

A broken *critical* rule fails the attempt automatically (the score is capped below the pass mark) and flags the
session for the learner's managers; *major* rules flag without failing."""
from __future__ import annotations

import difflib
import json
import logging
import re
import unicodedata
from typing import Any, Optional

from ..config import settings
from ..models import Scenario

log = logging.getLogger("aalai.compliance")

STATUSES_FAILING = {"missed", "violated"}
_WORD = re.compile(r"\w+", re.UNICODE)


# ── rule config ─────────────────────────────────────────────────────────────────

def clean_rules(raw: Any) -> list[dict[str, Any]]:
    """Validate and normalise a rule list coming from the builder or the seed."""
    out, seen = [], set()
    for i, r in enumerate(raw or []):
        if not isinstance(r, dict) or not str(r.get("text", "")).strip():
            continue
        rid = re.sub(r"[^a-z0-9_-]", "", str(r.get("id") or "").lower())[:40] or f"r{i + 1}"
        while rid in seen:
            rid += "x"
        seen.add(rid)
        within = r.get("within_turns")
        out.append({
            "id": rid,
            "kind": "forbidden" if r.get("kind") == "forbidden" else "required",
            "text": str(r["text"]).strip()[:300],
            "phrases": [p.strip()[:120] for p in (r.get("phrases") or []) if isinstance(p, str) and p.strip()][:30],
            "severity": "major" if r.get("severity") == "major" else "critical",
            "within_turns": int(within) if isinstance(within, (int, float, str)) and str(within).isdigit() and int(within) > 0 else None,
        })
    return out[:25]


def config_of(s: Scenario) -> dict[str, Any]:
    c = s.compliance
    return {"framework": c.get("framework", ""), "live_alerts": c.get("live_alerts", True), "rules": clean_rules(c.get("rules"))}


# ── phrase matching ─────────────────────────────────────────────────────────────

def words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFKC", text or "").lower())


def _match_tokens(pat: list[str], toks: list[str], i: int) -> bool:
    if not pat:
        return True
    p = pat[0]
    if p == "*":  # gap of 0–4 words
        return any(_match_tokens(pat[1:], toks, j) for j in range(i, min(len(toks), i + 4) + 1))
    if i >= len(toks):
        return False
    ok = toks[i].startswith(p[:-1]) if p.endswith("*") and len(p) > 1 else toks[i] == p
    return ok and _match_tokens(pat[1:], toks, i + 1)


def _pattern(phrase: str) -> list[str]:
    out = []
    for raw in phrase.lower().split():
        if raw == "*":
            out.append("*")
            continue
        star = raw.endswith("*")
        ws = words(raw)
        if ws:
            if star:
                ws[-1] += "*"
            out.extend(ws)
    return out


def phrase_in(phrase: str, text: str) -> bool:
    pat, toks = _pattern(phrase), words(text)
    return bool(pat) and any(_match_tokens(pat, toks, i) for i in range(len(toks)))


def first_hit(phrases: list[str], text: str) -> Optional[str]:
    return next((p for p in phrases if phrase_in(p, text)), None)


def live_alerts(s: Scenario, text: str) -> list[dict[str, Any]]:
    """Forbidden phrases in one trainee utterance, for an in-call warning (practice mode)."""
    cfg = config_of(s)
    if not cfg["live_alerts"]:
        return []
    return [{"rule_id": r["id"], "text": r["text"], "phrase": hit, "severity": r["severity"]}
            for r in cfg["rules"] if r["kind"] == "forbidden" and (hit := first_hit(r["phrases"], text))]


def _excerpt(text: str, phrase: str, width: int = 140) -> str:
    """The part of the utterance around the matched phrase."""
    first = next((w for w in _pattern(phrase) if w != "*"), "").rstrip("*")
    pos = text.lower().find(first) if first else -1
    if pos < 0 or len(text) <= width:
        return text[:width]
    start = max(0, pos - width // 3)
    return ("…" if start else "") + text[start:start + width] + ("…" if start + width < len(text) else "")


def find_quote(quote: str, learner: list[tuple[int, str]]) -> Optional[int]:
    """Index of the trainee turn that contains (or very nearly contains) the quote."""
    q = " ".join(words(quote))
    if len(q) < 4:
        return None
    for idx, text in learner:
        t = " ".join(words(text))
        if q in t:
            return idx
        m = difflib.SequenceMatcher(None, q, t, autojunk=False).find_longest_match(0, len(q), 0, len(t))
        if m.size >= 0.85 * len(q):
            return idx
    return None


# ── checking a whole conversation ───────────────────────────────────────────────

def _learner_turns(history: list[tuple[str, str]]) -> list[tuple[int, str]]:
    return [(i, t) for i, (sp, t) in enumerate(history) if sp == "learner"]


def phrase_check(rules: list[dict[str, Any]], history: list[tuple[str, str]]) -> dict[str, dict[str, Any]]:
    learner = _learner_turns(history)
    out: dict[str, dict[str, Any]] = {}
    for r in rules:
        scope = learner[: r["within_turns"]] if r["kind"] == "required" and r["within_turns"] else learner
        hit = next(((i, t, p) for i, t in scope if (p := first_hit(r["phrases"], t))), None)
        if hit:
            i, t, p = hit
            out[r["id"]] = {"status": "met" if r["kind"] == "required" else "violated", "turn": i,
                            "quote": _excerpt(t, p), "matched": p, "source": "phrase"}
    return out


async def ai_check(s: Scenario, rules: list[dict[str, Any]], history: list[tuple[str, str]]) -> dict[str, dict[str, Any]]:
    if not settings.llm_enabled or not rules:
        return {}
    from .llm import _json_chat
    transcript = "\n".join(f"[{i}] {'TRAINEE' if sp == 'learner' else 'PERSONA'}: {t}" for i, (sp, t) in enumerate(history))
    rule_txt = "\n".join(
        f"- id={r['id']} | {'MUST DO' if r['kind'] == 'required' else 'MUST NOT'}: {r['text']}"
        + (f" (within the trainee's first {r['within_turns']} turns)" if r["within_turns"] else "")
        + (f" | e.g. {', '.join(r['phrases'][:6])}" if r["phrases"] else "") for r in rules)
    messages = [
        {"role": "system", "content": (
            "You are a strict but fair compliance auditor reviewing a training roleplay. Judge ONLY what the TRAINEE said; "
            "the PERSONA's lines never count, but the trainee agreeing to or repeating a forbidden claim does. "
            "Paraphrases, other languages and code-mixed speech count the same as the example phrases.\n"
            "For a MUST DO rule answer 'met' only if the trainee clearly did it (inside the turn window if one is given), else 'missed'. "
            "For a MUST NOT rule answer 'violated' if the trainee said or clearly implied it, else 'ok'.\n"
            "For 'met' and 'violated' give the turn index and the trainee's exact words (copied verbatim from the transcript).\n"
            f"Context: scenario '{s.title}'; the trainee is {s.learner_role}.\n"
            'Return JSON {"rules":[{"id":"<rule id>","status":"met|missed|violated|ok","turn":<index or null>,'
            '"quote":"<verbatim trainee words or empty>","explanation":"<one sentence>"}]}')},
        {"role": "user", "content": f"RULES:\n{rule_txt}\n\nTRANSCRIPT:\n{transcript}"},
    ]
    try:
        data = await _json_chat(messages, settings.openai_eval_model, temperature=0)
    except Exception as e:  # noqa: BLE001 - phrase matching still runs
        log.warning("Compliance AI check failed: %s", e)
        return {}
    return {str(x.get("id")): x for x in data.get("rules", []) if isinstance(x, dict)}


def combine(rules: list[dict[str, Any]], history: list[tuple[str, str]], phrase: dict[str, dict[str, Any]],
            ai: dict[str, dict[str, Any]], ai_ran: bool) -> dict[str, Any]:
    learner = _learner_turns(history)
    results = []
    for r in rules:
        p, a = phrase.get(r["id"]), ai.get(r["id"]) or {}
        res: dict[str, Any] = {"id": r["id"], "kind": r["kind"], "text": r["text"], "severity": r["severity"],
                               "within_turns": r["within_turns"], "turn": None, "quote": "", "source": None,
                               "explanation": str(a.get("explanation") or "")[:300]}
        scope = learner[: r["within_turns"]] if r["kind"] == "required" and r["within_turns"] else learner
        verified = find_quote(str(a.get("quote") or ""), scope) if a.get("quote") else None
        want = "met" if r["kind"] == "required" else "violated"
        if p:  # an exact phrase is conclusive either way
            res.update(status=p["status"], turn=p["turn"], quote=p["quote"], source="phrase", matched=p["matched"])
        elif a.get("status") == want and verified is not None:
            res.update(status=want, turn=verified, quote=str(a["quote"])[:300], source="ai")
        elif a.get("status") == "met" and r["within_turns"] and (late := find_quote(str(a.get("quote") or ""), learner)) is not None:
            res.update(status="missed", turn=late, quote=str(a["quote"])[:300], source="ai",
                       explanation=f"Said too late: only after the first {r['within_turns']} turns.")
        elif a.get("status") == want:  # the AI says so but its quote isn't in the transcript: a person decides
            res.update(status="review", quote=str(a.get("quote") or "")[:300], source="ai",
                       explanation=(res["explanation"] + " (quote could not be matched to the transcript)").strip())
        elif r["kind"] == "forbidden":
            res.update(status="ok", source="ai" if ai_ran else "phrase")
        elif r["within_turns"] and (late := next(((i, t, h) for i, t in learner if (h := first_hit(r["phrases"], t))), None)):
            res.update(status="missed", turn=late[0], quote=_excerpt(late[1], late[2]), source="phrase",
                       explanation=f"Said too late: only after the first {r['within_turns']} turns.")
        elif ai_ran or r["phrases"]:
            res.update(status="missed", source="ai" if ai_ran else "phrase")
        else:  # nothing to check it with (demo mode, no phrases)
            res.update(status="review", explanation="No phrases set and no AI auditor available; needs a manual check.")
        results.append(res)
    return summarise(results)


def summarise(results: list[dict[str, Any]], framework: str = "") -> dict[str, Any]:
    live = [r for r in results if not r.get("dismissed")]
    critical = [r for r in live if r["severity"] == "critical" and r["status"] in STATUSES_FAILING]
    major = [r for r in live if r["severity"] == "major" and r["status"] in STATUSES_FAILING]
    review = [r for r in live if r["status"] == "review"]
    status = "fail" if critical else "flagged" if (major or review) else "pass"
    return {"status": status, "rules": results, "critical_failures": len(critical), "major_failures": len(major),
            "needs_review": len(review), "framework": framework}


async def check(s: Scenario, history: list[tuple[str, str]]) -> Optional[dict[str, Any]]:
    cfg = config_of(s)
    if not cfg["rules"]:
        return None
    phrase = phrase_check(cfg["rules"], history)
    pending = [r for r in cfg["rules"] if r["id"] not in phrase]
    ai = await ai_check(s, pending, history) if pending else {}
    out = combine(cfg["rules"], history, phrase, ai, ai_ran=settings.llm_enabled and bool(pending))
    out["framework"] = cfg["framework"]
    return out


def apply_to_scoring(sc: dict[str, Any], comp: Optional[dict[str, Any]]) -> None:
    """Cap the overall score below the pass mark while a critical rule is broken (and lift the cap when it isn't)."""
    sc.setdefault("uncapped_overall", sc["overall"])
    sc["adjustments"] = [a for a in sc.get("adjustments", []) if not a.get("compliance")]
    base = sc["uncapped_overall"]
    if comp and comp["status"] == "fail":
        cap = max(0, int(sc.get("pass_mark") or 70) - 1)
        if base > cap:
            sc["adjustments"].append({"reason": f"Compliance: {comp['critical_failures']} critical rule(s) broken, automatic fail (capped at {cap})",
                                      "points": round(cap - base, 1), "compliance": True})
        overall = min(base, cap)
    else:
        overall = base
    from .scoring import level_for
    sc.update({"overall": round(overall, 1), "level": level_for(overall), "passed": overall >= int(sc.get("pass_mark") or 70),
               "compliance_fail": bool(comp and comp["status"] == "fail")})


def rules_json(rules: Any) -> str:
    return json.dumps(clean_rules(rules), ensure_ascii=False)

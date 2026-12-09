"""xAPI (Tin Can) statements for completed roleplays, and delivery to a Learning Record Store."""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Optional

import httpx

from ..config import LANGUAGES, settings
from ..models import Certificate, LearningPath, RoleplaySession, Scenario, User

log = logging.getLogger("aalai.xapi")

XAPI_VERSION = "1.0.3"
VERB = {
    "completed": "http://adlnet.gov/expapi/verbs/completed",
    "passed": "http://adlnet.gov/expapi/verbs/passed",
    "failed": "http://adlnet.gov/expapi/verbs/failed",
    "earned": "https://w3id.org/xapi/dod-isd/verbs/earned",
}
ACTIVITY_TYPE = "http://adlnet.gov/expapi/activities/simulation"
EXT = "https://aalai.ai/xapi/extensions"
# Fixed namespace so a session's statement ids are stable: re-sending never creates duplicates in the LRS.
_NS = uuid.UUID("5d0b8f3e-2a7c-4c1e-9f41-6a1e2b9d7c11")


def _base(base: str = "") -> str:
    return (settings.public_base_url or base or "https://aalai.local").rstrip("/")


def actor(u: User) -> dict[str, Any]:
    # xAPI allows exactly one identifier per Agent; LMSs match learners by email.
    return {"objectType": "Agent", "name": u.name, "mbox": f"mailto:{u.email}"}


def activity(s: Scenario, base: str = "") -> dict[str, Any]:
    return {"objectType": "Activity", "id": f"{_base(base)}/scenarios/{s.id}",
            "definition": {"type": ACTIVITY_TYPE, "name": {"en-US": s.title},
                           "description": {"en-US": s.description[:500]}}}


def _duration(seconds: Optional[float]) -> Optional[str]:
    if seconds is None:
        return None
    seconds = max(0, int(seconds))
    return f"PT{seconds // 3600}H{seconds % 3600 // 60}M{seconds % 60}S"


def session_statements(rs: RoleplaySession, u: User, s: Scenario, cert: Optional[Certificate] = None,
                       base: str = "") -> list[dict[str, Any]]:
    """`completed` plus `passed`/`failed` for an evaluated session, and `earned` when it produced a certificate."""
    if rs.status != "COMPLETED" or rs.overall_score is None:
        return []
    ev = json.loads(rs.evaluation_json or "{}")
    metrics = json.loads(rs.metrics_json or "{}")
    sc = ev.get("scoring") or {}
    passed = bool(sc.get("passed", rs.overall_score >= 70))
    result = {
        "score": {"scaled": round(rs.overall_score / 100, 4), "raw": round(rs.overall_score, 1), "min": 0, "max": 100},
        "success": passed, "completion": True,
        "extensions": {f"{EXT}/level": sc.get("level"), f"{EXT}/breakdown": sc.get("breakdown"),
                       f"{EXT}/competencies": ev.get("competencies"), f"{EXT}/outcome": ev.get("outcome")},
    }
    if (d := _duration(metrics.get("duration_seconds"))):
        result["duration"] = d
    context = {
        "platform": f"{settings.org_name} Roleplay",
        "language": rs.language if rs.language in LANGUAGES else "en-IN",
        "registration": str(uuid.uuid5(_NS, rs.id)),
        "contextActivities": {"category": [{"objectType": "Activity", "id": f"{_base(base)}/categories/{s.category}"}]},
        "extensions": {f"{EXT}/session_id": rs.id, f"{EXT}/team": u.team, f"{EXT}/focus": rs.focus,
                       f"{EXT}/report": f"{_base(base)}/report/{rs.id}"},
    }
    ts = (rs.ended_at or rs.started_at).isoformat()
    obj, who = activity(s, base), actor(u)

    def stmt(verb: str, res: dict[str, Any]) -> dict[str, Any]:
        return {"id": str(uuid.uuid5(_NS, f"{rs.id}:{verb}")), "actor": who,
                "verb": {"id": VERB[verb], "display": {"en-US": verb}}, "object": obj,
                "result": res, "context": context, "timestamp": ts}

    out = [stmt("completed", {k: v for k, v in result.items() if k != "success"}),
           stmt("passed" if passed else "failed", result)]
    if cert and cert.session_id == rs.id and not cert.revoked:
        out.append(stmt("earned", {**result, "extensions": {**result["extensions"], f"{EXT}/certificate": cert.code,
                                                             f"{EXT}/verify_url": f"{_base(base)}/verify/{cert.code}"}}))
    return out


def path_statements(p: LearningPath, u: User, cert: Optional[Certificate], average: Optional[float],
                    base: str = "") -> list[dict[str, Any]]:
    """`completed` (and `earned` with the certificate) for a finished learning path."""
    obj = {"objectType": "Activity", "id": f"{_base(base)}/paths/{p.id}",
           "definition": {"type": "http://adlnet.gov/expapi/activities/course", "name": {"en-US": p.title},
                          "description": {"en-US": p.description[:500]}}}
    result: dict[str, Any] = {"completion": True, "success": True}
    if average is not None:
        result["score"] = {"scaled": round(average / 100, 4), "raw": round(average, 1), "min": 0, "max": 100}
    ts = (cert.updated_at if cert else None)
    key = f"path:{p.id}:{u.id}"

    def stmt(verb: str, res: dict[str, Any]) -> dict[str, Any]:
        s = {"id": str(uuid.uuid5(_NS, f"{key}:{verb}")), "actor": actor(u),
             "verb": {"id": VERB[verb], "display": {"en-US": verb}}, "object": obj, "result": res,
             "context": {"platform": f"{settings.org_name} Roleplay", "registration": str(uuid.uuid5(_NS, key))}}
        if ts:
            s["timestamp"] = ts.isoformat()
        return s

    out = [stmt("completed", result)]
    if cert and not cert.revoked:
        out.append(stmt("earned", {**result, "extensions": {f"{EXT}/certificate": cert.code,
                                                            f"{EXT}/verify_url": f"{_base(base)}/verify/{cert.code}"}}))
    return out


async def send(statements: list[dict[str, Any]]) -> tuple[bool, str]:
    """POST statements to the configured LRS. Returns (ok, detail); never raises."""
    if not settings.lrs_enabled:
        return False, "LRS not configured"
    if not statements:
        return True, "nothing to send"
    auth = (settings.lrs_username, settings.lrs_password) if settings.lrs_username else None
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(f"{settings.lrs_endpoint}/statements", json=statements, auth=auth,
                                  headers={"X-Experience-API-Version": XAPI_VERSION})
        if r.status_code in (200, 204):
            return True, f"{len(statements)} statements"
        if r.status_code == 409:  # already stored (stable ids)
            return True, "already recorded"
        return False, f"LRS HTTP {r.status_code}: {r.text[:200]}"
    except httpx.HTTPError as e:
        log.warning("LRS delivery failed: %s", e)
        return False, f"LRS unreachable: {e.__class__.__name__}"

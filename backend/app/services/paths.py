"""Learning paths: ordered scenarios that unlock one by one, with a path certificate at the end.

Progress is derived from the learner's completed sessions, so practice done before enrolling counts
(recognition of prior learning) and manager score adjustments are reflected automatically.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from sqlmodel import Session, select

from ..models import (Certificate, LearningPath, PathEnrollment, PathStep, RoleplaySession, Scenario, User,
                      utcnow)
from . import scoring
from .certificates import new_code
from .notify import notify


def steps_of(db: Session, path_id: str) -> list[PathStep]:
    return list(db.exec(select(PathStep).where(PathStep.path_id == path_id).order_by(PathStep.position)).all())


def _best_scores(db: Session, user_id: str, scenario_ids: list[str]) -> dict[str, tuple[float, int, str]]:
    """scenario_id -> (best score, attempts, best session id) over completed sessions."""
    out: dict[str, tuple[float, int, str]] = {}
    if not scenario_ids:
        return out
    rows = db.exec(select(RoleplaySession).where(RoleplaySession.user_id == user_id,
                                                 RoleplaySession.status == "COMPLETED",
                                                 RoleplaySession.scenario_id.in_(scenario_ids))).all()
    for r in rows:
        if r.overall_score is None:
            continue
        best, n, sid = out.get(r.scenario_id, (-1.0, 0, ""))
        out[r.scenario_id] = (r.overall_score, n + 1, r.id) if r.overall_score > best else (best, n + 1, sid)
    return out


def progress(db: Session, path: LearningPath, user_id: str, steps: Optional[list[PathStep]] = None) -> dict[str, Any]:
    """Per-step status: passed / current (unlocked, not yet passed) / locked."""
    steps = steps if steps is not None else steps_of(db, path.id)
    scen = {s.id: s for s in db.exec(select(Scenario).where(Scenario.id.in_([st.scenario_id for st in steps]))).all()} if steps else {}
    best = _best_scores(db, user_id, [st.scenario_id for st in steps])
    items, prefix, passed_n, total = [], True, 0, 0.0
    for st in steps:
        mark = st.min_score if st.min_score is not None else path.pass_mark
        score, attempts, session_id = best.get(st.scenario_id, (None, 0, None))
        passed = score is not None and score >= mark
        # A step passed out of order still shows as passed, but only the unbroken run from step 1 counts.
        state = "passed" if passed else "current" if prefix else "locked"
        if prefix and passed:
            passed_n += 1
            total += score
        if not passed:
            prefix = False
        s = scen.get(st.scenario_id)
        items.append({"step_id": st.id, "position": st.position, "scenario_id": st.scenario_id,
                      "title": s.title if s else "(removed scenario)", "category": s.category if s else "",
                      "difficulty": s.difficulty if s else "", "duration_minutes": s.duration_minutes if s else None,
                      "min_score": mark, "best_score": score, "attempts": attempts, "session_id": session_id,
                      "state": state})
    n = len(steps)
    return {"steps": items, "passed": passed_n, "total": n, "percent": round(passed_n / n * 100) if n else 0,
            "completed": n > 0 and passed_n == n, "average_score": round(total / passed_n, 1) if passed_n else None,
            "next": next((i for i in items if i["state"] == "current"), None)}


def _issue_path_certificate(db: Session, path: LearningPath, user_id: str, prog: dict[str, Any],
                            steps: list[PathStep]) -> tuple[Certificate, str]:
    avg = prog["average_score"] or 0.0
    cert = db.exec(select(Certificate).where(Certificate.user_id == user_id, Certificate.path_id == path.id)).first()
    action = "issued" if cert is None or cert.revoked else "upgraded"
    if cert is None:
        cert = Certificate(code=new_code(), user_id=user_id, scenario_id=steps[-1].scenario_id, path_id=path.id,
                           score=avg, level=scoring.level_for(avg))
    elif cert.revoked:
        cert.code, cert.revoked, cert.revoked_reason, cert.issued_at = new_code(), False, "", utcnow()
    elif cert.score >= avg:
        return cert, "unchanged"
    cert.score, cert.level, cert.pass_mark = round(avg, 1), scoring.level_for(avg), path.pass_mark
    cert.competencies_json = json.dumps(_merged_competencies(db, [s["session_id"] for s in prog["steps"] if s["session_id"]]))
    cert.updated_at = utcnow()
    db.add(cert)
    return cert, action


def _merged_competencies(db: Session, session_ids: list[str]) -> dict[str, float]:
    acc: dict[str, list[float]] = {}
    for sid in session_ids:
        rs = db.get(RoleplaySession, sid)
        for k, v in (json.loads(rs.evaluation_json or "{}").get("competencies") or {}).items() if rs else []:
            if isinstance(v, (int, float)):
                acc.setdefault(k, []).append(float(v))
    return {k: round(sum(v) / len(v), 1) for k, v in acc.items()}


def sync_enrollment(db: Session, enr: PathEnrollment, notify_user: bool = True) -> dict[str, Any]:
    """Recompute one enrollment after a score changed. Returns an update record (event: none | step | completed).

    Does not commit."""
    path = db.get(LearningPath, enr.path_id)
    if not path:
        return {"event": "none"}
    steps = steps_of(db, path.id)
    prog = progress(db, path, enr.user_id, steps)
    before = enr.steps_passed
    enr.steps_passed = prog["passed"]
    out: dict[str, Any] = {"event": "none", "path_id": path.id, "title": path.title, "passed": prog["passed"],
                           "total": prog["total"], "certificate": None, "next": prog["next"],
                           "average_score": prog["average_score"]}
    if prog["completed"]:
        cert, action = _issue_path_certificate(db, path, enr.user_id, prog, steps)
        if enr.status != "COMPLETED":
            enr.status, enr.completed_at = "COMPLETED", utcnow()
            out["event"] = "completed"
            if notify_user:
                notify(db, enr.user_id, "path_completed", f"Learning path completed: {path.title}",
                       f"Average score {round(prog['average_score'] or 0)}. Your certificate is ready.", "/certificates")
        if action in ("issued", "upgraded"):
            out["certificate"] = {"id": cert.id, "code": cert.code, "action": action}
            out["_cert"] = cert
    elif prog["passed"] > before:
        out["event"] = "step"
        if notify_user and prog["next"]:
            notify(db, enr.user_id, "path_step", f"Next step unlocked in {path.title}",
                   f"Step {prog['passed'] + 1}: {prog['next']['title']}", f"/paths/{path.id}")
    db.add(enr)
    return out


def on_scored(db: Session, user_id: str, scenario_id: str) -> list[dict[str, Any]]:
    """Called after a session is scored or re-scored: update every enrollment whose path uses the scenario."""
    path_ids = {st.path_id for st in db.exec(select(PathStep).where(PathStep.scenario_id == scenario_id)).all()}
    if not path_ids:
        return []
    enrs = db.exec(select(PathEnrollment).where(PathEnrollment.user_id == user_id,
                                                PathEnrollment.path_id.in_(path_ids))).all()
    return [u for u in (sync_enrollment(db, e) for e in enrs) if u["event"] != "none" or u.get("certificate")]


def visible_to(path: LearningPath, user: User) -> bool:
    if user.role == "admin" or path.created_by == user.id:
        return True
    if user.role == "manager" and (path.team in (None, user.team)):
        return True
    return path.is_published and path.team in (None, user.team)

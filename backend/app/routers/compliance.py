"""Compliance dashboard for managers: breach rates per rule and learner, flagged sessions, review actions, CSV export."""
from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import audit
from ..db import get_db
from ..models import Role, RoleplaySession, Scenario, SessionReview, User, utcnow
from ..responses import ok
from ..security import require_role
from ..services import compliance as svc
from ..services.notify import notify
from .reviews import _is_reviewer, apply_score
from .sessions import _load_owned

router = APIRouter(prefix="/api/v1/compliance", tags=["compliance"])
manager = require_role(Role.MANAGER, Role.ADMIN)


def _sessions(db: Session, user: User, days: int, status: str = "all") -> list[tuple[RoleplaySession, User, Scenario]]:
    since = utcnow() - timedelta(days=days)
    q = (select(RoleplaySession, User, Scenario).join(User, User.id == RoleplaySession.user_id)
         .join(Scenario, Scenario.id == RoleplaySession.scenario_id)
         .where(RoleplaySession.compliance_status != None, RoleplaySession.ended_at >= since))  # noqa: E711
    if user.role == Role.MANAGER:
        q = q.where(User.team == user.team)
    if status != "all":
        q = q.where(RoleplaySession.compliance_status == status)
    return list(db.exec(q.order_by(RoleplaySession.ended_at.desc())).all())


def _comp(rs: RoleplaySession) -> dict[str, Any]:
    return (json.loads(rs.evaluation_json or "{}").get("compliance")) or {"rules": [], "status": rs.compliance_status}


def _row(rs: RoleplaySession, u: User, s: Scenario) -> dict[str, Any]:
    c = _comp(rs)
    broken = [r for r in c["rules"] if r["status"] in svc.STATUSES_FAILING and not r.get("dismissed")]
    return {"session_id": rs.id, "learner": u.name, "learner_id": u.id, "team": u.team, "scenario": s.title,
            "scenario_id": s.id, "framework": c.get("framework", ""), "status": rs.compliance_status,
            "score": rs.overall_score, "ended_at": rs.ended_at.isoformat() if rs.ended_at else None,
            "broken": [{"id": r["id"], "text": r["text"], "kind": r["kind"], "severity": r["severity"], "quote": r.get("quote", "")}
                       for r in broken],
            "needs_review": sum(1 for r in c["rules"] if r["status"] == "review" and not r.get("dismissed")),
            "dismissed": sum(1 for r in c["rules"] if r.get("dismissed"))}


@router.get("/overview")
def overview(days: int = 30, user: User = Depends(manager), db: Session = Depends(get_db)):
    days = max(1, min(days, 365))
    rows = _sessions(db, user, days)
    totals = {"sessions": len(rows), "pass": 0, "flagged": 0, "fail": 0}
    by_rule: dict[tuple[str, str], dict[str, Any]] = {}
    by_learner: dict[str, dict[str, Any]] = defaultdict(lambda: {"sessions": 0, "fail": 0, "flagged": 0})
    for rs, u, s in rows:
        totals[rs.compliance_status or "pass"] = totals.get(rs.compliance_status or "pass", 0) + 1
        bl = by_learner[u.id]
        bl.update(name=u.name, team=u.team)
        bl["sessions"] += 1
        if rs.compliance_status in ("fail", "flagged"):
            bl[rs.compliance_status] += 1
        for r in _comp(rs)["rules"]:
            k = (s.id, r["id"])
            e = by_rule.setdefault(k, {"scenario": s.title, "scenario_id": s.id, "rule_id": r["id"], "text": r["text"],
                                       "kind": r["kind"], "severity": r["severity"], "checked": 0, "broken": 0, "review": 0})
            e["checked"] += 1
            if not r.get("dismissed"):
                e["broken"] += r["status"] in svc.STATUSES_FAILING
                e["review"] += r["status"] == "review"
    rules = sorted(by_rule.values(), key=lambda e: (-(e["broken"] / e["checked"]), e["scenario"]))
    for e in rules:
        e["breach_rate"] = round(100 * e["broken"] / e["checked"])
    learners = sorted(({"learner_id": k, **v} for k, v in by_learner.items()), key=lambda x: (-x["fail"], -x["flagged"], x["name"]))
    totals["pass_rate"] = round(100 * totals["pass"] / totals["sessions"]) if totals["sessions"] else None
    flagged = [_row(rs, u, s) for rs, u, s in rows if rs.compliance_status in ("fail", "flagged")][:100]
    return ok({"days": days, "totals": totals, "rules": rules, "learners": learners, "flagged": flagged})


@router.get("/sessions")
def sessions(status: Literal["all", "pass", "flagged", "fail"] = "all", days: int = 30,
             user: User = Depends(manager), db: Session = Depends(get_db)):
    return ok([_row(rs, u, s) for rs, u, s in _sessions(db, user, max(1, min(days, 365)), status)])


@router.get("/export.csv")
def export_csv(days: int = 90, user: User = Depends(manager), db: Session = Depends(get_db)):
    """One line per rule per session: an audit trail of what was checked, the verdict and the evidence."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["session_id", "ended_at", "learner", "team", "scenario", "framework", "session_status", "score",
                "rule_id", "rule", "kind", "severity", "verdict", "source", "turn", "evidence", "dismissed", "reviewer_note"])
    for rs, u, s in _sessions(db, user, max(1, min(days, 730))):
        c = _comp(rs)
        for r in c["rules"]:
            w.writerow([rs.id, rs.ended_at.isoformat() if rs.ended_at else "", u.name, u.team, s.title, c.get("framework", ""),
                        rs.compliance_status, rs.overall_score, r["id"], r["text"], r["kind"], r["severity"], r["status"],
                        r.get("source") or "", r.get("turn") if r.get("turn") is not None else "", r.get("quote", ""),
                        "yes" if r.get("dismissed") else "", (r.get("decision") or {}).get("reason", "")])
    audit.emit(db, "COMPLIANCE_EXPORTED", actor=user.id, detail=f"days={days}")
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="compliance.csv"'})


PAST = {"dismiss": "dismissed", "confirm": "confirmed", "restore": "restored"}


class DecisionIn(BaseModel):
    action: Literal["dismiss", "confirm", "restore"]
    reason: str = Field(default="", max_length=500)


@router.post("/sessions/{session_id}/rules/{rule_id}")
def decide(session_id: str, rule_id: str, body: DecisionIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    """A reviewer settles one rule: dismiss a false positive, confirm a finding (or an item awaiting review), or undo."""
    rs = _load_owned(db, session_id, user, allow_reviewers=True)
    if not _is_reviewer(db, user, rs):
        raise HTTPException(403, "You cannot review your own session")
    ev = json.loads(rs.evaluation_json or "{}")
    comp = ev.get("compliance")
    rule = next((r for r in (comp or {}).get("rules", []) if r["id"] == rule_id), None)
    if not rule:
        raise HTTPException(404, "Rule not found on this session")
    if body.action == "dismiss" and not body.reason.strip():
        raise HTTPException(400, {"code": "REASON_REQUIRED", "message": "Say why this finding is being dismissed."})
    if body.action == "dismiss":
        rule["dismissed"] = True
    elif body.action == "restore":
        rule.pop("dismissed", None)
    else:  # confirm
        rule.pop("dismissed", None)
        if rule["status"] == "review":
            rule["status"] = "violated" if rule["kind"] == "forbidden" else "missed"
            rule["source"] = "reviewer"
    rule["decision"] = {"action": body.action, "by": user.name, "reason": body.reason.strip(), "at": utcnow().isoformat()}
    before = rs.compliance_status
    new = svc.summarise(comp["rules"], comp.get("framework", ""))
    ev["compliance"] = new
    rs.evaluation_json = json.dumps(ev, ensure_ascii=False)
    rs.compliance_status = new["status"]
    db.add(rs)
    db.flush()
    sc = ev.get("scoring") or {}
    r = db.get(SessionReview, rs.id)
    base = r.adjusted_score if r and r.adjusted_score is not None else sc.get("uncapped_overall", rs.overall_score or 0)
    events = apply_score(db, rs, base, ev.get("review"))  # re-applies (or lifts) the automatic-fail cap
    if before != new["status"]:
        s = db.get(Scenario, rs.scenario_id)
        notify(db, rs.user_id, "compliance", f"Compliance result updated: {new['status']}",
               f"{user.name} {PAST[body.action]} “{rule['text'][:120]}” on {s.title if s else 'your session'}.", f"/report/{rs.id}")
    db.commit()
    ref = audit.emit(db, f"COMPLIANCE_RULE_{PAST[body.action].upper()}", actor=user.id, target=rule_id,
                     session_id=rs.id, detail=f"{before}->{new['status']} {body.reason[:200]}")
    return ok({"compliance": new, "overall_score": rs.overall_score, "events": events}, audit_ref=ref)

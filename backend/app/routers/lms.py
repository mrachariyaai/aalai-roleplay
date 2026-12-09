"""LMS integration: xAPI statements (export + push to an LRS), CSV completions, SCORM 1.2 packages."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlmodel import Session, select

from .. import audit
from ..config import settings
from ..db import get_db
from ..models import Certificate, Role, RoleplaySession, Scenario, User
from ..responses import ok
from ..security import require_role
from ..services import scoring, xapi
from ..services.scorm import build_package

router = APIRouter(prefix="/api/v1/lms", tags=["lms"])
Manager = require_role(Role.MANAGER, Role.ADMIN)


def _base(request: Request) -> str:
    return settings.public_base_url or str(request.base_url).rstrip("/")


def _parse_since(since: Optional[str]) -> Optional[datetime]:
    if not since:
        return None
    try:
        d = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, "since must be an ISO date, e.g. 2026-01-31")
    return d.replace(tzinfo=None) if d.tzinfo else d


def _completed(db: Session, viewer: User, since: Optional[str], limit: int = 5000):
    """Completed sessions the viewer manages (own team for managers), oldest first, with users/scenarios/certs."""
    users = {u.id: u for u in db.exec(select(User)).all()
             if viewer.role == Role.ADMIN or u.team == viewer.team}
    q = select(RoleplaySession).where(RoleplaySession.status == "COMPLETED").order_by(RoleplaySession.ended_at)
    cutoff = _parse_since(since)
    rows = [r for r in db.exec(q).all() if r.user_id in users
            and (cutoff is None or (r.ended_at and r.ended_at.replace(tzinfo=None) >= cutoff))][:min(limit, 5000)]
    scen = {s.id: s for s in db.exec(select(Scenario)).all()}
    certs = {c.session_id: c for c in db.exec(select(Certificate)).all()}
    return [(r, users[r.user_id], scen[r.scenario_id], certs.get(r.id)) for r in rows if r.scenario_id in scen]


@router.get("/status")
def status(request: Request, user: User = Depends(Manager)):
    return ok({"lrs_configured": settings.lrs_enabled, "lrs_endpoint": settings.lrs_endpoint or None,
               "app_url": _base(request), "public_base_url_set": bool(settings.public_base_url),
               "xapi_version": xapi.XAPI_VERSION, "scorm_version": "1.2"})


@router.get("/xapi/statements")
def export_statements(request: Request, since: Optional[str] = None, limit: int = 1000,
                      user: User = Depends(Manager), db: Session = Depends(get_db)):
    """xAPI statements for completed sessions, ready to import into any LRS."""
    base = _base(request)
    stmts = [s for r, u, sc, c in _completed(db, user, since, limit) for s in xapi.session_statements(r, u, sc, c, base)]
    audit.emit(db, "LMS_EXPORT", actor=user.id, detail=f"xapi statements={len(stmts)}")
    return ok({"statements": stmts, "count": len(stmts)})


@router.post("/xapi/sync")
async def sync_statements(request: Request, since: Optional[str] = None,
                          user: User = Depends(Manager), db: Session = Depends(get_db)):
    """Re-send statements to the configured LRS (ids are stable, so this never creates duplicates)."""
    if not settings.lrs_enabled:
        raise HTTPException(400, {"code": "LRS_NOT_CONFIGURED", "message": "Set LRS_ENDPOINT (and credentials) on the server."})
    base = _base(request)
    stmts = [s for r, u, sc, c in _completed(db, user, since) for s in xapi.session_statements(r, u, sc, c, base)]
    sent, failed, detail = 0, 0, ""
    for i in range(0, len(stmts), 100):
        good, detail = await xapi.send(stmts[i:i + 100])
        sent, failed = (sent + len(stmts[i:i + 100]), failed) if good else (sent, failed + len(stmts[i:i + 100]))
    ref = audit.emit(db, "LMS_SYNC", actor=user.id, outcome="SUCCESS" if not failed else "FAILED",
                     detail=f"sent={sent} failed={failed} {detail}")
    return ok({"sent": sent, "failed": failed, "detail": detail}, audit_ref=ref)


COLUMNS = ["learner_name", "learner_email", "team", "scenario_id", "scenario_title", "category", "language",
           "completed_at", "duration_minutes", "score", "level", "status", "pass_mark", "content", "delivery",
           "outcome", "assignment_id", "certificate_code", "session_id"]


@router.get("/completions.csv")
def completions_csv(request: Request, since: Optional[str] = None,
                    user: User = Depends(Manager), db: Session = Depends(get_db)):
    """One row per completed roleplay — for LMS/HRIS bulk upload or spreadsheets."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    n = 0
    for r, u, s, c in _completed(db, user, since):
        ev, m = json.loads(r.evaluation_json or "{}"), json.loads(r.metrics_json or "{}")
        sc = ev.get("scoring") or {}
        bd = sc.get("breakdown") or {}
        passed = sc.get("passed", (r.overall_score or 0) >= scoring.DEFAULT_PASS_MARK)
        row = [u.name, u.email, u.team, s.id, s.title, s.category, r.language,
               r.ended_at.isoformat() if r.ended_at else "", round(m.get("duration_seconds", 0) / 60, 1),
               r.overall_score, sc.get("level") or scoring.level_for(r.overall_score), "passed" if passed else "failed",
               sc.get("pass_mark", scoring.DEFAULT_PASS_MARK), bd.get("content"), bd.get("delivery"), bd.get("outcome"),
               r.assignment_id or "", c.code if c and not c.revoked else "", r.id]
        # neutralise spreadsheet formula injection in free-text cells
        w.writerow(["'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in row])
        n += 1
    audit.emit(db, "LMS_EXPORT", actor=user.id, detail=f"csv rows={n}")
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="aalai-completions.csv"'})


@router.get("/scorm/{scenario_id}.zip")
def scorm_package(scenario_id: str, request: Request, mastery: int = scoring.DEFAULT_PASS_MARK,
                  user: User = Depends(Manager), db: Session = Depends(get_db)):
    """SCORM 1.2 package that launches this scenario inside the LMS and reports score + pass/fail."""
    s = db.get(Scenario, scenario_id)
    if not s:
        raise HTTPException(404, "Scenario not found")
    if not 0 <= mastery <= 100:
        raise HTTPException(400, "mastery must be 0–100")
    data = build_package(s, _base(request), mastery)
    audit.emit(db, "LMS_SCORM_EXPORT", actor=user.id, target=s.id, detail=f"mastery={mastery}")
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="aalai-{s.id}-scorm12.zip"'})

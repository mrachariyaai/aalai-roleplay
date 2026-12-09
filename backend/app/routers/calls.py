"""Real-call analysis: upload a recording or transcript, get it scored, practise the customer it came from."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlmodel import Session, select

from .. import audit
from ..config import LANGUAGES, settings
from ..db import engine, get_db
from ..models import CallAnalysis, Role, RoleplaySession, Scenario, User
from ..responses import ok
from ..security import current_user
from ..services import calls as svc
from ..services import llm, retention, sarvam, scoring
from ..services.metrics import compute_metrics
from ..services.notify import notify

log = logging.getLogger("aalai.calls")
router = APIRouter(prefix="/api/v1/calls", tags=["calls"])

TEXT_EXT = {".txt", ".vtt", ".srt", ".text"}
CATEGORIES = set(svc.ROLE) | {"custom"}
_tasks: set[asyncio.Task] = set()


def _can_see(viewer: User, owner: Optional[User]) -> bool:
    if owner is None:
        return False
    return viewer.id == owner.id or viewer.role == Role.ADMIN or (viewer.role == Role.MANAGER and viewer.team == owner.team)


def call_out(c: CallAnalysis, owner: Optional[User] = None, full: bool = False) -> dict[str, Any]:
    d: dict[str, Any] = {"id": c.id, "title": c.title, "source": c.source, "category": c.category, "language": c.language,
                         "status": c.status, "error": c.error, "overall_score": c.overall_score,
                         "duration_seconds": c.duration_seconds, "redacted": c.redacted,
                         "rubric_scenario_id": c.rubric_scenario_id, "practice_scenario_id": c.practice_scenario_id,
                         "created_at": c.created_at.isoformat(), "user_id": c.user_id, "legal_hold": c.legal_hold,
                         "transcript_purged_at": c.transcript_purged_at.isoformat() if c.transcript_purged_at else None}
    if owner:
        d["owner"] = {"id": owner.id, "name": owner.name, "team": owner.team}
    if full:
        d["turns"] = [{"index": i, **t} for i, t in enumerate(json.loads(c.turns_json or "[]"))]
        d["evaluation"] = json.loads(c.evaluation_json) if c.evaluation_json else None
    return d


def _load(db: Session, call_id: str, user: User) -> tuple[CallAnalysis, User]:
    c = db.get(CallAnalysis, call_id)
    owner = db.get(User, c.user_id) if c else None
    if not c or not _can_see(user, owner):
        raise HTTPException(404, "Call not found")
    return c, owner


async def _read_text(file: Optional[UploadFile], text: Optional[str]) -> Optional[str]:
    if text and text.strip():
        return text
    if file and Path(file.filename or "").suffix.lower() in TEXT_EXT:
        raw = await file.read(svc.MAX_TRANSCRIPT_CHARS * 4 + 1)
        return raw.decode("utf-8", errors="replace")
    return None


@router.post("/speakers")
async def preview_speakers(file: Optional[UploadFile] = File(None), text: Optional[str] = Form(None),
                           user: User = Depends(current_user)):
    """Speakers found in a transcript, with a sample line each, so the user can say which one they are."""
    raw = await _read_text(file, text)
    if raw is None:
        return ok({"speakers": [], "kind": "audio"})
    parsed = svc.parse_transcript(raw[:svc.MAX_TRANSCRIPT_CHARS])
    sample = {s: next(t for sp, t in parsed.turns if sp == s)[:160] for s in parsed.speakers}
    return ok({"kind": "transcript", "turns": len(parsed.turns),
               "speakers": [{"label": s, "sample": sample[s]} for s in parsed.speakers if s != "?"]})


@router.post("")
async def create_call(title: str = Form(..., max_length=120), category: str = Form("sales"),
                      language: str = Form("en-IN"), consent: bool = Form(False),
                      rubric_scenario_id: Optional[str] = Form(None), my_speaker: Optional[str] = Form(None),
                      text: Optional[str] = Form(None), file: Optional[UploadFile] = File(None),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Analyse a real conversation. Recordings are processed in memory and discarded; only the
    transcript (with personal details masked) and the analysis are kept."""
    if not consent:
        raise HTTPException(400, {"code": "CONSENT_REQUIRED", "message": "Confirm that you may use this conversation and that "
                                                                          "the participants were told it may be recorded."})
    if category not in CATEGORIES:
        raise HTTPException(400, f"Unknown category '{category}'")
    if language not in LANGUAGES:
        raise HTTPException(400, f"Unsupported language '{language}'")
    base = None
    if rubric_scenario_id:
        base = db.get(Scenario, rubric_scenario_id)
        if not base or base.private_to not in (None, user.id):
            raise HTTPException(404, "Scenario not found")
    raw_text = await _read_text(file, text)
    blob, suffix = None, ""
    if raw_text is None:
        if not file:
            raise HTTPException(400, "Upload a recording or a transcript, or paste the transcript text")
        if not settings.voice_enabled:
            raise HTTPException(503, {"code": "STT_UNAVAILABLE",
                                      "message": "Transcribing recordings needs SARVAM_API_KEY. You can upload a transcript instead."})
        blob = await file.read(svc.MAX_AUDIO_BYTES + 1)
        if len(blob) > svc.MAX_AUDIO_BYTES:
            raise HTTPException(413, f"Recordings can be up to {svc.MAX_AUDIO_BYTES // 1024 // 1024} MB")
        if not blob:
            raise HTTPException(400, "The file is empty")
        suffix = Path(file.filename or "").suffix.lower()
    elif len(raw_text) > svc.MAX_TRANSCRIPT_CHARS:
        raise HTTPException(413, "Transcript is too long (max ~120,000 characters)")
    c = CallAnalysis(user_id=user.id, title=title.strip() or "Call", source="audio" if blob else "transcript",
                     category=category, language=language, rubric_scenario_id=base.id if base else None)
    db.add(c)
    db.commit()
    audit.emit(db, "CALL_UPLOADED", actor=user.id, target=c.id, detail=f"source={c.source} consent=participants-informed")
    task = asyncio.create_task(process(c.id, blob, suffix, raw_text, my_speaker))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return ok(call_out(c, user))


async def process(call_id: str, blob: Optional[bytes], suffix: str, raw_text: Optional[str], my_speaker: Optional[str]) -> None:
    """Background pipeline: transcript -> speaker turns -> redaction -> metrics -> evaluation -> insights."""
    with Session(engine) as db:
        c = db.get(CallAnalysis, call_id)
        user = db.get(User, c.user_id)
        try:
            seconds = None
            if blob is not None:
                chunks, seconds = await asyncio.to_thread(svc.split_audio, blob, suffix)
                blob = None  # drop the recording as soon as it is cut up
                text = await svc.transcribe_chunks(chunks, c.language)
                history = await svc.split_speakers(text, c.category)
            else:
                parsed = svc.parse_transcript(raw_text or "")
                if len([s for s in parsed.speakers if s != "?"]) >= 2:
                    rep = my_speaker if my_speaker in parsed.speakers else await svc.pick_rep(parsed, c.category)
                    history = [("learner" if s == rep else "persona", t) for s, t in parsed.turns]
                else:
                    history = await svc.split_speakers(" ".join(t for _, t in parsed.turns), c.category)
            masked, total = [], 0
            for sp, t in history:
                t2, n = svc.redact(t)
                masked.append((sp, t2))
                total += n
            history = masked
            if not any(s == "learner" for s, _ in history) or not any(s == "persona" for s, _ in history):
                raise ValueError("Couldn't find two people talking in this conversation.")
            base = db.get(Scenario, c.rubric_scenario_id) if c.rubric_scenario_id else None
            scen = svc.rubric_scenario(c.category, c.language, base)
            metrics = compute_metrics([svc.FakeTurn(s, t) for s, t in history], c.language)
            metrics["hints_used"] = 0
            if seconds:
                metrics["duration_seconds"] = seconds
            lang = user.preferred_language or "en-IN"
            ev = await llm.evaluate(scen, history, metrics, feedback_language=lang)
            delivery = scoring.score_delivery(metrics, c.category)
            ev["scoring"] = scoring.composite(ev, delivery, metrics)
            ev["delivery"] = delivery
            ev["overall_score"] = ev["scoring"]["overall"]
            ev["competencies"] = scoring.competency_scores(ev, delivery["score"])
            library = db.exec(select(Scenario).where(Scenario.is_published == True, Scenario.private_to == None)).all()  # noqa: E711,E712
            done = db.exec(select(RoleplaySession).where(RoleplaySession.user_id == user.id, RoleplaySession.status == "COMPLETED")).all()
            passed = {r.scenario_id for r in done if (r.overall_score or 0) >= scoring.DEFAULT_PASS_MARK}
            from .sessions import _localize_plan
            ev["improvement_plan"] = await _localize_plan(scoring.improvement_plan(ev, delivery, "", library, passed, None), lang)
            ev["insights"] = await svc.insights(history, c.category, lang)
            ev["metrics"] = metrics
            c.turns_json = json.dumps([{"speaker": s, "text": t} for s, t in history], ensure_ascii=False)
            c.evaluation_json = json.dumps(ev, ensure_ascii=False)
            c.overall_score, c.redacted, c.duration_seconds, c.status = ev["overall_score"], total, seconds, "READY"
            notify(db, user.id, "call_ready", f"Your call analysis is ready: {c.title}",
                   f"Score {round(c.overall_score)}/100", f"/calls/{c.id}")
            db.add(c)
            retention.after_call_analysis(db, c)
            db.commit()
            audit.emit(db, "CALL_ANALYSED", actor=user.id, target=c.id, detail=f"score={c.overall_score} redacted={total}")
        except (ValueError, sarvam.VoiceUnavailable) as e:
            _fail(db, c, str(e))
        except Exception:  # noqa: BLE001
            log.exception("call analysis failed")
            _fail(db, c, "Analysis failed. Please try again.")


def _fail(db: Session, c: CallAnalysis, message: str) -> None:
    db.rollback()
    c = db.get(CallAnalysis, c.id)
    c.status, c.error = "FAILED", message[:300]
    db.add(c)
    db.commit()
    audit.emit(db, "CALL_ANALYSED", actor=c.user_id, target=c.id, outcome="FAILED", detail=c.error)


@router.get("")
def list_calls(scope: str = "mine", user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(CallAnalysis, User).join(User, User.id == CallAnalysis.user_id).order_by(CallAnalysis.created_at.desc())
    if scope == "team" and user.role in (Role.MANAGER, Role.ADMIN):
        rows = [(c, u) for c, u in db.exec(q).all() if _can_see(user, u)]
    else:
        rows = db.exec(q.where(CallAnalysis.user_id == user.id)).all()
    return ok([call_out(c, u) for c, u in rows[:200]])


@router.get("/{call_id}")
def get_call(call_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c, owner = _load(db, call_id, user)
    if owner.id != user.id:
        audit.emit(db, "CALL_VIEWED", actor=user.id, target=c.id)
    return ok(call_out(c, owner, full=True))


@router.delete("/{call_id}")
def delete_call(call_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c, owner = _load(db, call_id, user)
    if owner.id != user.id and user.role != Role.ADMIN:
        raise HTTPException(403, "Only the owner can delete this call")
    if c.legal_hold or owner.legal_hold:
        raise HTTPException(409, {"code": "LEGAL_HOLD", "message": "This call is on legal hold and cannot be deleted"})
    db.delete(c)
    db.commit()
    return ok({"deleted": call_id}, audit_ref=audit.emit(db, "CALL_DELETED", actor=user.id, target=call_id))


@router.post("/{call_id}/practice")
async def make_practice(call_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Create a personal practice scenario that recreates this customer and their objections."""
    c, owner = _load(db, call_id, user)
    if owner.id != user.id:
        raise HTTPException(403, "Only the owner can create practice from this call")
    if c.status != "READY":
        raise HTTPException(409, "The analysis is not ready yet")
    if c.practice_scenario_id and db.get(Scenario, c.practice_scenario_id):
        return ok({"scenario_id": c.practice_scenario_id, "created": False})
    ev = json.loads(c.evaluation_json or "{}")
    ins = ev.get("insights") or {}
    objections = "; ".join(o.get("objection", "") for o in ins.get("objections", []) if not o.get("handled_well")) or \
        "; ".join(o.get("objection", "") for o in ins.get("objections", []))
    brief = (f"{ins.get('practice_brief', '')}\nCustomer: {ins.get('customer_profile', '')}\n"
             f"Objections to raise: {objections}").strip()[:3000]
    data = await llm.generate_scenario(brief or c.title, c.language, "medium", c.category)
    rubric = (db.get(Scenario, c.rubric_scenario_id).rubric if c.rubric_scenario_id and db.get(Scenario, c.rubric_scenario_id)
              else data.get("rubric") or svc.DEFAULT_RUBRIC)
    title = data.get("title") if settings.llm_enabled else c.title  # demo mode has no real title generator
    s = Scenario(title=f"Practice: {str(title or c.title)[:100]}", category=c.category,
                 difficulty=data.get("difficulty") or "medium", language=c.language,
                 description=str(data.get("description", ""))[:2000], learner_role=str(data.get("learner_role", ""))[:200],
                 learner_objective=str(data.get("learner_objective", ""))[:500], persona_name=str(data.get("persona_name") or "Customer")[:80],
                 persona_role=str(data.get("persona_role") or "Customer")[:120],
                 persona_personality=str(data.get("persona_personality", ""))[:1000],
                 persona_background=str(data.get("persona_background", ""))[:2000],
                 persona_hidden_goals=(str(data.get("persona_hidden_goals", "")) + (f" Raise these concerns: {objections}" if objections else ""))[:2000],
                 opening_line=str(data.get("opening_line", ""))[:500], rubric_json=json.dumps(rubric),
                 tags="from-real-call", is_published=False, created_by=user.id, private_to=user.id)
    db.add(s)
    c.practice_scenario_id = s.id
    db.add(c)
    db.commit()
    ref = audit.emit(db, "CALL_PRACTICE_CREATED", actor=user.id, target=s.id, detail=f"call={c.id}")
    return ok({"scenario_id": s.id, "created": True}, audit_ref=ref)

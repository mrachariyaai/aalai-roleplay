"""Live roleplay sessions: start, voice/text turns, coach hints, finish & evaluation, reports."""
from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import audit
from ..db import get_db
from ..config import settings
from ..models import (Assignment, Certificate, Notification, ReviewComment, Role, RoleplaySession, Scenario, SessionReview, Turn,
                      User, utcnow, LearningPath, Persona)
from ..responses import ok
from ..security import current_user
from ..services import compliance, engagement, llm, paths, sarvam, scoring, xapi
from ..services.certificates import cert_out, issue_if_passed
from ..services.metrics import compute_metrics
from ..services.avatars import avatar_versions
from ..services.notify import notify

log = logging.getLogger("aalai.sessions")
router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])

MAX_AUDIO_BYTES = 10 * 1024 * 1024


class StartIn(BaseModel):
    scenario_id: str
    consent_transcript: bool = False
    assignment_id: Optional[str] = None
    language: Optional[str] = None  # override scenario language (e.g. practise the same scenario in Tamil)
    focus: Optional[str] = None  # competency key to practise (scoring.COMPETENCIES)
    code_mix: bool = False  # learner will mix English with the scenario language (e.g. Hinglish)
    twist: bool = True  # let the persona throw one of the scenario's curveballs


class TextTurnIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    audio_ms: Optional[int] = None
    voice: bool = True  # synthesize the persona reply


# ----------------------------------------------------------------------------- helpers
def _load_owned(db: Session, session_id: str, user: User, allow_reviewers: bool = False) -> RoleplaySession:
    """Fetch a session enforcing ownership (managers of the same team / admins may read)."""
    rs = db.get(RoleplaySession, session_id)
    if not rs:
        raise HTTPException(404, "Session not found")
    if rs.user_id == user.id:
        return rs
    if allow_reviewers:
        owner = db.get(User, rs.user_id)
        if user.role == Role.ADMIN or (user.role == Role.MANAGER and owner and owner.team == user.team):
            return rs
    raise HTTPException(403, "Not permitted to access this session")


def _require_active(rs: RoleplaySession) -> None:
    if rs.status != "ACTIVE":
        raise HTTPException(409, f"Session is {rs.status}")


def _history(db: Session, session_id: str) -> list[Turn]:
    return list(db.exec(select(Turn).where(Turn.session_id == session_id).order_by(Turn.id)).all())


def _scenario_for(db: Session, rs: RoleplaySession) -> Scenario:
    s = db.get(Scenario, rs.scenario_id)
    if not s:
        raise HTTPException(404, "Scenario missing")
    if rs.language != s.language:  # language override: run the persona in the session language
        s = s.model_copy(update={"language": rs.language})
    return s


async def _speak(text: str, s: Scenario, enabled: bool = True) -> dict[str, Any]:
    """TTS via Sarvam; falls back to the browser's speech synthesis on failure."""
    if not enabled:
        return {"audios": [], "tts": "none"}
    try:
        return {"audios": await sarvam.text_to_speech(text, s.language, s.voice_speaker, s.voice_pace), "tts": "sarvam"}
    except sarvam.VoiceUnavailable as e:
        log.info("TTS fallback to browser: %s", e)
        return {"audios": [], "tts": "browser"}


def _turn_out(t: Turn) -> dict[str, Any]:
    return {"id": t.id, "speaker": t.speaker, "text": t.text, "mood": t.mood,
            "audio_ms": t.audio_ms, "created_at": t.created_at.isoformat()}


def session_out(rs: RoleplaySession, s: Optional[Scenario] = None, turns: Optional[list[Turn]] = None,
                user: Optional[User] = None) -> dict[str, Any]:
    """Serialize a session (optionally with transcript + report)."""
    d: dict[str, Any] = {
        "id": rs.id, "scenario_id": rs.scenario_id, "user_id": rs.user_id, "status": rs.status,
        "language": rs.language, "persona_mood": rs.persona_mood, "hints_used": rs.hints_used,
        "started_at": rs.started_at.isoformat(), "ended_at": rs.ended_at.isoformat() if rs.ended_at else None,
        "overall_score": rs.overall_score, "assignment_id": rs.assignment_id,
        "focus": rs.focus, "code_mix": rs.code_mix,
        "twist": rs.curveball if rs.status != "ACTIVE" else None, "has_twist": bool(rs.curveball),
        "compliance_status": rs.compliance_status,
        "evaluation": json.loads(rs.evaluation_json) if rs.evaluation_json else None,
        "metrics": json.loads(rs.metrics_json) if rs.metrics_json else None,
    }
    if s:
        d["scenario"] = {"id": s.id, "title": s.title, "category": s.category, "difficulty": s.difficulty,
                         "persona_name": s.persona_name, "persona_role": s.persona_role, "persona_id": s.persona_id,
                         "avatar_version": avatar_versions([s.persona_id]).get(s.persona_id or ""),
                         "learner_role": s.learner_role, "learner_objective": s.learner_objective,
                         "max_turns": s.max_turns, "duration_minutes": s.duration_minutes,
                         "voice_speaker": s.voice_speaker, "language": rs.language,
                         "compliance": compliance.config_of(s) if s.compliance_json not in ("", "{}") else None}
    if turns is not None:
        d["turns"] = [_turn_out(t) for t in turns]
    if user:
        d["learner"] = {"id": user.id, "name": user.name, "team": user.team}
    return d


async def _persona_turn(db: Session, rs: RoleplaySession, s: Scenario, learner_text: str,
                        audio_ms: Optional[int], voice: bool) -> dict[str, Any]:
    """Store the learner's utterance, get the persona's in-character reply, synthesize it."""
    db.add(Turn(session_id=rs.id, speaker="learner", text=learner_text, audio_ms=audio_ms))
    db.commit()
    turns = _history(db, rs.id)
    result = await llm.persona_reply(s, [(t.speaker, t.text) for t in turns], twist=rs.curveball or "")
    persona_turn = Turn(session_id=rs.id, speaker="persona", text=result["reply"], mood=result["mood"])
    rs.persona_mood = result["mood"]
    db.add(persona_turn)
    db.add(rs)
    db.commit()
    learner_turns = sum(1 for t in turns if t.speaker == "learner")
    limit_reached = learner_turns >= s.max_turns
    speech = await _speak(result["reply"], s, voice)
    return {
        "learner_text": learner_text,
        "compliance_alerts": compliance.live_alerts(s, learner_text),
        "reply": result["reply"],
        "mood": result["mood"],
        "conversation_over": result["end_conversation"] or limit_reached,
        "limit_reached": limit_reached,
        "turns_used": learner_turns,
        **speech,
    }


async def _score(db: Session, rs: RoleplaySession, s: Scenario, evaluation: dict[str, Any],
                 metrics: dict[str, Any], feedback_lang: str, comp: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Composite score, competency profile, improvement plan and comparison with the previous attempt."""
    pass_mark = scoring.DEFAULT_PASS_MARK
    if rs.assignment_id and (a := db.get(Assignment, rs.assignment_id)):
        pass_mark = a.min_score
    delivery = scoring.score_delivery(metrics, s.category)
    evaluation["scoring"] = scoring.composite(evaluation, delivery, metrics, pass_mark)
    if comp:
        evaluation["compliance"] = comp
        compliance.apply_to_scoring(evaluation["scoring"], comp)
    evaluation["delivery"] = delivery
    evaluation["overall_score"] = evaluation["scoring"]["overall"]
    evaluation["competencies"] = scoring.competency_scores(evaluation, delivery["score"])
    evaluation["focus"] = rs.focus

    library = db.exec(select(Scenario).where(Scenario.is_published == True)).all()  # noqa: E712
    done = db.exec(select(RoleplaySession).where(RoleplaySession.user_id == rs.user_id,
                                                 RoleplaySession.status == "COMPLETED")).all()
    passed_ids = {r.scenario_id for r in done if (r.overall_score or 0) >= scoring.DEFAULT_PASS_MARK}
    plan = scoring.improvement_plan(evaluation, delivery, s.id, library, passed_ids, rs.focus)
    evaluation["improvement_plan"] = await _localize_plan(plan, feedback_lang)

    prev = max((r for r in done if r.scenario_id == s.id and r.id != rs.id and r.evaluation_json),
               key=lambda r: r.started_at, default=None)
    evaluation["comparison"] = scoring.compare(evaluation, json.loads(prev.evaluation_json), prev.overall_score) if prev else None
    return evaluation


async def _localize_plan(plan: list[dict[str, Any]], language: str) -> list[dict[str, Any]]:
    """Translate the static technique library parts of the plan into the learner's feedback language."""
    if language.startswith("en") or not plan:
        return plan
    refs: list[tuple[dict, str]] = []
    for item in plan:
        refs += [(item, "label"), (item["technique"], "how"), (item, "drill")]
        refs += [(t, "how") for t in item["more_techniques"]]
    try:
        out = await llm.translate_texts([d[k] for d, k in refs], language)
    except Exception:  # noqa: BLE001  (never fail a report over translation)
        return plan
    for (d, k), v in zip(refs, out):
        d[k] = v
    return plan


def flag_for_managers(db: Session, learner: User, s: Scenario, rs: RoleplaySession, comp: dict[str, Any]) -> None:
    """Tell the learner's managers (and admins without a team match) about a failed or flagged compliance attempt."""
    broken = [r for r in comp["rules"] if r["status"] in compliance.STATUSES_FAILING]
    what = "; ".join(f"{'broke' if r['kind'] == 'forbidden' else 'missed'}: {r['text']}" for r in broken[:3]) or "needs review"
    title = (f"⚠️ Compliance fail: {learner.name}" if comp["status"] == "fail" else f"🚩 Compliance flag: {learner.name}") + f" · {s.title}"
    for m in db.exec(select(User).where(User.role.in_([Role.MANAGER, Role.ADMIN]), User.active == True,  # noqa: E712
                                        User.team == learner.team, User.id != learner.id)).all():
        notify(db, m.id, "compliance", title, what, f"/report/{rs.id}")
    audit.emit(db, "COMPLIANCE_FAIL" if comp["status"] == "fail" else "COMPLIANCE_FLAG", actor=learner.id, target=s.id,
               session_id=rs.id, outcome="FAILURE" if comp["status"] == "fail" else "SUCCESS",
               detail=f"critical={comp['critical_failures']} major={comp['major_failures']} review={comp['needs_review']}", commit=False)


def pick_curveball(db: Session, s: Scenario) -> Optional[str]:
    """One random twist from the scenario's own curveballs and its library persona's, so repeat attempts differ."""
    pool = list(s.curveballs)
    if s.persona_id and (p := db.get(Persona, s.persona_id)):
        pool += [c for c in p.curveballs if c not in pool]
    return random.choice(pool) if pool else None


# ----------------------------------------------------------------------------- endpoints
@router.post("")
async def start_session(body: StartIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Start a roleplay. Requires explicit consent to process voice and store the transcript for feedback."""
    if not body.consent_transcript:
        audit.emit(db, "SESSION_START", actor=user.id, target=body.scenario_id, outcome="CONSENT_DENIED")
        raise HTTPException(400, {"code": "CONSENT_REQUIRED",
                                  "message": "Consent is required to process your voice and store the transcript for scoring."})
    s = db.get(Scenario, body.scenario_id)
    if not s or (s.private_to and s.private_to != user.id) or \
            (not s.is_published and user.role == Role.LEARNER and s.private_to != user.id):
        raise HTTPException(404, "Scenario not found")
    if body.assignment_id:
        a = db.get(Assignment, body.assignment_id)
        if not a or a.learner_id != user.id:
            raise HTTPException(404, "Assignment not found")
        if a.status == "PENDING":
            a.status = "IN_PROGRESS"
            db.add(a)
    language = body.language or s.language
    if body.focus and body.focus not in scoring.COMPETENCIES:
        raise HTTPException(400, f"Unknown focus '{body.focus}'")
    rs = RoleplaySession(user_id=user.id, scenario_id=s.id, assignment_id=body.assignment_id,
                         consent_transcript=True, language=language, focus=body.focus, code_mix=body.code_mix,
                         curveball=pick_curveball(db, s) if body.twist else None)
    db.add(rs)
    db.commit()
    s = _scenario_for(db, rs)

    # Persona opens the conversation (scripted line, or generated if none / language overridden).
    if s.opening_line and language == db.get(Scenario, s.id).language:
        opening, mood = s.opening_line, "neutral"
    else:
        r = await llm.persona_reply(s, [("learner", "(The call/meeting has just started. Greet and open in character.)")])
        opening, mood = r["reply"], r["mood"]
    db.add(Turn(session_id=rs.id, speaker="persona", text=opening, mood=mood))
    rs.persona_mood = mood
    db.add(rs)
    db.commit()
    ref = audit.emit(db, "SESSION_STARTED", actor=user.id, target=s.id, session_id=rs.id, detail="consent=transcript+voice")
    speech = await _speak(opening, s)
    return ok({"session": session_out(rs, s, _history(db, rs.id)), "opening": opening, "mood": mood, **speech},
              audit_ref=ref, session_id=rs.id)


@router.post("/{session_id}/turn")
async def text_turn(session_id: str, body: TextTurnIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Learner sends a typed (or client-transcribed) message; persona replies (with voice)."""
    rs = _load_owned(db, session_id, user)
    _require_active(rs)
    s = _scenario_for(db, rs)
    data = await _persona_turn(db, rs, s, body.text.strip(), body.audio_ms, body.voice)
    return ok(data, session_id=rs.id)


@router.post("/{session_id}/turn/audio")
async def audio_turn(session_id: str, audio: UploadFile = File(...), audio_ms: Optional[int] = Form(None),
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Learner speaks: Sarvam STT -> OpenAI persona -> Sarvam TTS. Audio is processed in memory, never stored."""
    rs = _load_owned(db, session_id, user)
    _require_active(rs)
    s = _scenario_for(db, rs)
    blob = await audio.read()
    if not blob:
        raise HTTPException(400, "Empty audio")
    if len(blob) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Audio clip too large; keep each turn under ~30 seconds")
    try:
        stt = await sarvam.speech_to_text(blob, audio.filename or "turn.webm", audio.content_type or "audio/webm", rs.language,
                                          mode="codemix" if rs.code_mix else "transcribe")
    except sarvam.VoiceUnavailable as e:
        raise HTTPException(503, {"code": "STT_UNAVAILABLE", "message": str(e)})
    text = stt["transcript"]
    if not text:
        return ok({"learner_text": "", "reply": None, "no_speech": True}, session_id=rs.id)
    data = await _persona_turn(db, rs, s, text, audio_ms, True)
    data["detected_language"] = stt.get("language_code")
    return ok(data, session_id=rs.id)


@router.post("/{session_id}/hint")
async def hint(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Live whisper-coach suggestion. Usage is tracked and shown in the report."""
    rs = _load_owned(db, session_id, user)
    _require_active(rs)
    s = _scenario_for(db, rs)
    focus = scoring.COMPETENCIES[rs.focus]["label"] if rs.focus in scoring.COMPETENCIES else None
    data = await llm.coach_hint(s, [(t.speaker, t.text) for t in _history(db, rs.id)], focus, user.preferred_language)
    rs.hints_used += 1
    db.add(rs)
    db.commit()
    return ok(data, session_id=rs.id)


@router.post("/{session_id}/end")
async def end_session(session_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Finish the roleplay: compute metrics, run the AI evaluator against the rubric, update assignments."""
    rs = _load_owned(db, session_id, user)
    _require_active(rs)
    s = _scenario_for(db, rs)
    turns = _history(db, rs.id)
    if not any(t.speaker == "learner" for t in turns):
        rs.status, rs.ended_at = "ABANDONED", utcnow()
        db.add(rs)
        db.commit()
        ref = audit.emit(db, "SESSION_ABANDONED", actor=user.id, target=s.id, session_id=rs.id)
        return ok(session_out(rs, s, turns), audit_ref=ref, session_id=rs.id)
    metrics = compute_metrics(turns, rs.language)
    metrics["duration_seconds"] = int((utcnow() - rs.started_at.replace(tzinfo=utcnow().tzinfo)).total_seconds())
    metrics["hints_used"] = rs.hints_used
    feedback_lang = user.preferred_language or "en-IN"
    history = [(t.speaker, t.text) for t in turns]
    evaluation, comp = await asyncio.gather(
        llm.evaluate(s, history, metrics, feedback_language=feedback_lang, focus=rs.focus, twist=rs.curveball or ""),
        compliance.check(s, history))
    evaluation = await _score(db, rs, s, evaluation, metrics, feedback_lang, comp)
    rs.compliance_status = comp["status"] if comp else None
    rs.status, rs.ended_at = "COMPLETED", utcnow()
    rs.overall_score = evaluation["overall_score"]
    rs.evaluation_json = json.dumps(evaluation, ensure_ascii=False)
    rs.metrics_json = json.dumps(metrics, ensure_ascii=False)
    db.add(rs)
    if rs.assignment_id:
        a = db.get(Assignment, rs.assignment_id)
        if a and a.status != "PASSED":
            a.status = "PASSED" if rs.overall_score >= a.min_score else "ATTEMPTED"
            db.add(a)
    issued = issue_if_passed(db, rs, evaluation)
    db.flush()
    path_updates = paths.on_scored(db, user.id, rs.scenario_id)
    db.flush()
    new_badges = engagement.award(db, user, rs.id)
    if comp and comp["status"] != "pass":
        flag_for_managers(db, user, s, rs, comp)
    db.commit()
    ref = audit.emit(db, "SESSION_EVALUATED", actor=user.id, target=s.id, session_id=rs.id,
                     detail=f"score={rs.overall_score}")
    base = str(request.base_url).rstrip("/")
    out = session_out(rs, s, turns)
    out["certificate"] = None
    if issued:
        cert, action = issued
        audit.emit(db, f"CERTIFICATE_{action.upper()}", actor=user.id, target=cert.id, session_id=rs.id,
                   detail=f"score={cert.score} level={cert.level}")
        out["certificate"] = {**cert_out(cert, user, s, base), "action": action}
    out["new_badges"] = new_badges
    out["path_updates"] = []
    for u in path_updates:
        cert = u.pop("_cert", None)
        out["path_updates"].append(u)
        if u["event"] == "completed":
            audit.emit(db, "PATH_COMPLETED", actor=user.id, target=u["path_id"], detail=f"avg={u['average_score']}")
            if settings.lrs_enabled and (p := db.get(LearningPath, u["path_id"])):
                _push_xapi(xapi.path_statements(p, user, cert, u["average_score"], settings.public_base_url or base), p.id)
    if settings.lrs_enabled:
        _push_xapi(xapi.session_statements(rs, user, s, issued[0] if issued else None, settings.public_base_url or base), rs.id)
    return ok(out, audit_ref=ref, session_id=rs.id)


_background: set[asyncio.Task] = set()


def _push_xapi(statements: list[dict[str, Any]], session_id: str) -> None:
    """Send to the LRS without delaying the learner's report; the outcome is written to the audit log."""
    async def run() -> None:
        good, detail = await xapi.send(statements)
        from ..db import engine  # local import: a fresh DB session outside the request
        with Session(engine) as db:
            audit.emit(db, "LMS_XAPI_SENT", session_id=session_id, outcome="SUCCESS" if good else "FAILED", detail=detail)
    task = asyncio.create_task(run())
    _background.add(task)
    task.add_done_callback(_background.discard)


@router.get("")
def my_sessions(status: Optional[str] = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The caller's session history (newest first)."""
    q = select(RoleplaySession).where(RoleplaySession.user_id == user.id)
    if status:
        q = q.where(RoleplaySession.status == status)
    rows = db.exec(q.order_by(RoleplaySession.started_at.desc())).all()
    scen = {s.id: s for s in db.exec(select(Scenario)).all()}
    return ok([session_out(r, scen.get(r.scenario_id)) for r in rows])


@router.get("/{session_id}")
def get_session(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Full session report with transcript (owner, their team manager, or admin)."""
    rs = _load_owned(db, session_id, user, allow_reviewers=True)
    owner = db.get(User, rs.user_id)
    if rs.user_id != user.id:
        audit.emit(db, "REPORT_VIEWED", actor=user.id, target=rs.user_id, session_id=rs.id)
    out = session_out(rs, db.get(Scenario, rs.scenario_id), _history(db, rs.id), owner)
    cert = db.exec(select(Certificate).where(Certificate.session_id == rs.id)).first()
    out["certificate"] = {"id": cert.id, "code": cert.code, "status": "revoked" if cert.revoked else "valid"} if cert else None
    return ok(out, session_id=rs.id)


@router.delete("/{session_id}")
def delete_session(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Learner exercises their right to erase a session transcript and report."""
    rs = _load_owned(db, session_id, user)
    for c in db.exec(select(ReviewComment).where(ReviewComment.session_id == rs.id)).all():
        db.delete(c)
    if (rv := db.get(SessionReview, rs.id)):
        db.delete(rv)
    for n in db.exec(select(Notification).where(Notification.link == f"/report/{rs.id}")).all():
        db.delete(n)
    db.flush()
    for t in _history(db, rs.id):
        db.delete(t)
    for c in db.exec(select(Certificate).where(Certificate.session_id == rs.id)).all():
        c.session_id = None  # the achievement stays; the transcript behind it is erased
        db.add(c)
    db.flush()
    db.delete(rs)
    db.commit()
    ref = audit.emit(db, "SESSION_DELETED", actor=user.id, target=rs.scenario_id, session_id=session_id)
    return ok({"deleted": session_id}, audit_ref=ref)

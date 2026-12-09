"""Scenario library, builder and AI scenario generator."""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select

from .. import audit
from ..config import LANGUAGES, SPEAKERS, settings
from ..db import get_db
from ..models import Role, RoleplaySession, Scenario, User
from ..responses import ok
from ..security import current_user, require_role
from ..services import llm, sarvam
from ..services import compliance as compliance_svc
from ..services.avatars import avatar_versions

router = APIRouter(prefix="/api/v1/scenarios", tags=["scenarios"])

CATEGORIES = {
    "sales": "Sales",
    "customer_service": "Customer Service",
    "negotiation": "Negotiation",
    "interview": "Interviews",
    "leadership": "Leadership & Management",
    "hr": "HR Conversations",
    "healthcare": "Healthcare",
    "collections": "Collections & Banking",
    "custom": "Custom",
}


class RubricItem(BaseModel):
    name: str
    description: str = ""
    competency: Optional[str] = None  # key of scoring.COMPETENCIES (auto-mapped when empty)
    weight: float = Field(default=1, ge=0.1, le=10)


class ScenarioIn(BaseModel):
    title: str
    category: str = "custom"
    difficulty: str = "medium"
    language: str = "en-IN"
    description: str = ""
    learner_role: str = ""
    learner_objective: str = ""
    persona_name: str
    persona_role: str
    persona_personality: str = ""
    persona_background: str = ""
    persona_hidden_goals: str = ""
    opening_line: str = ""
    voice_speaker: str = "priya"
    voice_pace: float = Field(default=1.0, ge=0.5, le=2.0)
    rubric: list[RubricItem] = Field(default_factory=list)
    max_turns: int = Field(default=20, ge=2, le=60)
    duration_minutes: int = Field(default=10, ge=1, le=60)
    tags: str = ""
    is_published: bool = True
    persona_id: Optional[str] = None
    curveballs: list[str] = Field(default_factory=list, max_length=12)
    compliance: Optional[dict[str, Any]] = None  # {"framework", "live_alerts", "rules": [...]}


class GenerateIn(BaseModel):
    brief: str = Field(min_length=5, max_length=2000)
    language: str = "en-IN"
    difficulty: str = "medium"
    category: Optional[str] = None
    save: bool = False


class PreviewIn(BaseModel):
    text: str = Field(max_length=500)
    language: str = "en-IN"
    speaker: Optional[str] = None
    pace: float = 1.0


def scenario_out(s: Scenario, stats: Optional[dict[str, Any]] = None, avatars: Optional[dict[str, int]] = None) -> dict[str, Any]:
    """Serialize a scenario for the API. `avatar_version` is set when the linked persona has a picture."""
    d = s.model_dump(exclude={"rubric_json", "curveballs_json", "compliance_json"})
    d["compliance"] = compliance_svc.config_of(s) if s.compliance_json not in ("", "{}") else None
    d["avatar_version"] = (avatars if avatars is not None else avatar_versions([s.persona_id])).get(s.persona_id or "")
    d["rubric"] = s.rubric
    d["curveballs"] = s.curveballs
    d["created_at"] = s.created_at.isoformat()
    d["category_label"] = CATEGORIES.get(s.category, s.category.title())
    d["language_label"] = LANGUAGES.get(s.language, s.language)
    if stats is not None:
        d["stats"] = stats
    return d


def _validate(body: ScenarioIn) -> None:
    if body.language not in LANGUAGES:
        raise HTTPException(400, f"Unsupported language {body.language}")
    if body.difficulty not in {"easy", "medium", "hard"}:
        raise HTTPException(400, "difficulty must be easy|medium|hard")
    if not body.rubric:
        body.rubric = [RubricItem(name="Communication", description="Clarity, empathy and structure", weight=1)]


def _apply(s: Scenario, body: ScenarioIn) -> None:
    s.curveballs_json = json.dumps([c.strip()[:300] for c in body.curveballs if c.strip()], ensure_ascii=False)
    c = body.compliance or {}
    rules = compliance_svc.clean_rules(c.get("rules"))
    s.compliance_json = json.dumps({"framework": str(c.get("framework") or "")[:120], "live_alerts": bool(c.get("live_alerts", True)),
                                    "rules": rules}, ensure_ascii=False) if rules else "{}"
    data = body.model_dump(exclude={"rubric", "curveballs", "compliance"})
    for k, v in data.items():
        setattr(s, k, v)
    s.rubric_json = json.dumps([r.model_dump() for r in body.rubric])


@router.get("/meta")
def meta():
    """Lookup values for the UI: categories, languages, voices, and which providers are live."""
    return ok({
        "categories": CATEGORIES, "languages": LANGUAGES, "speakers": SPEAKERS,
        "difficulties": ["easy", "medium", "hard"],
        "providers": {"llm": "openai" if settings.llm_enabled else "mock",
                      "voice": "sarvam" if settings.voice_enabled else "browser",
                      "live_voice": settings.voice_enabled,
                      "model": settings.openai_model},
    })


@router.get("")
def list_scenarios(category: Optional[str] = None, difficulty: Optional[str] = None, language: Optional[str] = None,
                   q: Optional[str] = None, include_drafts: bool = False,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Browse the scenario library with filters. Includes the caller's best score per scenario."""
    query = select(Scenario)
    if not (include_drafts and user.role in (Role.MANAGER, Role.ADMIN)):
        query = query.where(Scenario.is_published == True)  # noqa: E712
    query = query.where(Scenario.private_to == None)  # noqa: E711  (personal practice scenarios stay personal)
    if category:
        query = query.where(Scenario.category == category)
    if difficulty:
        query = query.where(Scenario.difficulty == difficulty)
    if language:
        query = query.where(Scenario.language == language)
    items = db.exec(query.order_by(Scenario.created_at)).all()
    if q:
        ql = q.lower()
        items = [s for s in items if ql in f"{s.title} {s.description} {s.tags} {s.persona_role}".lower()]
    rows = db.exec(
        select(RoleplaySession.scenario_id, func.count(), func.max(RoleplaySession.overall_score))
        .where(RoleplaySession.user_id == user.id, RoleplaySession.status == "COMPLETED")
        .group_by(RoleplaySession.scenario_id)
    ).all()
    mine = {sid: {"attempts": n, "best_score": best} for sid, n, best in rows}
    avatars = avatar_versions(s.persona_id for s in items)
    return ok([scenario_out(s, mine.get(s.id, {"attempts": 0, "best_score": None}), avatars) for s in items])


@router.get("/{scenario_id}")
def get_scenario(scenario_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Scenario detail."""
    s = db.get(Scenario, scenario_id)
    if not s or (s.private_to and s.private_to != user.id) or \
            (not s.is_published and user.role == Role.LEARNER and s.private_to != user.id):
        raise HTTPException(404, "Scenario not found")
    return ok(scenario_out(s))


@router.post("")
def create_scenario(body: ScenarioIn, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)),
                    db: Session = Depends(get_db)):
    """Create a scenario (scenario builder)."""
    _validate(body)
    s = Scenario(title=body.title, persona_name=body.persona_name, persona_role=body.persona_role, created_by=user.id)
    _apply(s, body)
    db.add(s)
    db.commit()
    ref = audit.emit(db, "SCENARIO_CREATED", actor=user.id, target=s.id)
    return ok(scenario_out(s), audit_ref=ref)


@router.put("/{scenario_id}")
def update_scenario(scenario_id: str, body: ScenarioIn, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)),
                    db: Session = Depends(get_db)):
    """Edit a scenario."""
    s = db.get(Scenario, scenario_id)
    if not s:
        raise HTTPException(404, "Scenario not found")
    _validate(body)
    _apply(s, body)
    db.add(s)
    db.commit()
    return ok(scenario_out(s), audit_ref=audit.emit(db, "SCENARIO_UPDATED", actor=user.id, target=s.id))


@router.delete("/{scenario_id}")
def delete_scenario(scenario_id: str, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)),
                    db: Session = Depends(get_db)):
    """Unpublish (soft-delete) a scenario so history and reports stay intact."""
    s = db.get(Scenario, scenario_id)
    if not s:
        raise HTTPException(404, "Scenario not found")
    s.is_published = False
    db.add(s)
    db.commit()
    return ok({"id": s.id, "is_published": False}, audit_ref=audit.emit(db, "SCENARIO_ARCHIVED", actor=user.id, target=s.id))


@router.post("/generate")
async def generate(body: GenerateIn, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)),
                   db: Session = Depends(get_db)):
    """AI scenario builder: brief -> complete scenario (optionally saved as a draft)."""
    if body.language not in LANGUAGES:
        raise HTTPException(400, f"Unsupported language {body.language}")
    data = await llm.generate_scenario(body.brief, body.language, body.difficulty, body.category)
    if data.get("category") not in CATEGORIES:
        data["category"] = body.category if body.category in CATEGORIES else "custom"
    data.setdefault("voice_speaker", settings.sarvam_default_speaker)
    if not body.save:
        return ok(data)
    try:
        sin = ScenarioIn(**{**data, "is_published": False})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Generated scenario was incomplete: {e}")
    _validate(sin)
    s = Scenario(title=sin.title, persona_name=sin.persona_name, persona_role=sin.persona_role, created_by=user.id)
    _apply(s, sin)
    db.add(s)
    db.commit()
    return ok(scenario_out(s), audit_ref=audit.emit(db, "SCENARIO_GENERATED", actor=user.id, target=s.id))


@router.post("/voice-preview")
async def voice_preview(body: PreviewIn, user: User = Depends(require_role(Role.MANAGER, Role.ADMIN))):
    """Hear a Sarvam voice before assigning it to a persona."""
    try:
        audios = await sarvam.text_to_speech(body.text, body.language, body.speaker, body.pace)
        return ok({"audios": audios, "tts": "sarvam"})
    except sarvam.VoiceUnavailable as e:
        return ok({"audios": [], "tts": "browser", "warning": str(e)})

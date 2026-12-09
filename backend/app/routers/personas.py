"""Persona library: reusable customer types with avatars (one picture per mood) and curveballs."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import audit
from ..config import resolve_speaker
from ..db import engine, get_db
from ..models import Persona, PersonaImage, Role, Scenario, User
from ..responses import ok
from ..security import require_role
from ..services import avatars
from ..services.llm import MOODS

log = logging.getLogger("aalai.personas")
router = APIRouter(prefix="/api/v1/personas", tags=["personas"])
manager = require_role(Role.MANAGER, Role.ADMIN)
_tasks: set[asyncio.Task] = set()


class PersonaIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    role: str = Field(min_length=1, max_length=120)
    archetype: str = Field(default="", max_length=80)
    personality: str = Field(default="", max_length=1000)
    background: str = Field(default="", max_length=2000)
    hidden_goals: str = Field(default="", max_length=2000)
    voice_speaker: str = "priya"
    voice_pace: float = Field(default=1.0, ge=0.5, le=2.0)
    appearance: str = Field(default="", max_length=600)
    curveballs: list[str] = Field(default_factory=list, max_length=12)
    team: Optional[str] = None


def _visible(p: Persona, user: User) -> bool:
    return user.role == Role.ADMIN or p.team in (None, user.team) or p.created_by == user.id


def _can_edit(p: Persona, user: User) -> bool:
    # Shared library personas (no team) are curated by every manager; team personas by that team's managers.
    return user.role == Role.ADMIN or p.created_by == user.id or p.team in (None, user.team)


def persona_out(p: Persona, moods: Optional[list[str]] = None, user: Optional[User] = None) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "role": p.role, "archetype": p.archetype, "personality": p.personality,
            "background": p.background, "hidden_goals": p.hidden_goals, "voice_speaker": p.voice_speaker,
            "voice_pace": p.voice_pace, "appearance": p.appearance, "curveballs": p.curveballs, "team": p.team,
            "avatar_status": p.avatar_status, "avatar_error": p.avatar_error, "avatar_version": p.avatar_version,
            "avatar_moods": moods or [], "can_edit": bool(user and _can_edit(p, user)),
            "created_at": p.created_at.isoformat()}


def _moods(db: Session, pid: str) -> list[str]:
    return list(db.exec(select(PersonaImage.mood).where(PersonaImage.persona_id == pid)).all()) if pid else []


def _load(db: Session, pid: str, user: User, edit: bool = False) -> Persona:
    p = db.get(Persona, pid)
    if not p or not _visible(p, user):
        raise HTTPException(404, "Persona not found")
    if edit and not _can_edit(p, user):
        raise HTTPException(403, "Not permitted to edit this persona")
    return p


def _apply(p: Persona, body: PersonaIn, user: User) -> None:
    if user.role == Role.MANAGER and body.team not in (None, user.team):
        raise HTTPException(403, "Managers can share personas with their own team or everyone")
    for k, v in body.model_dump(exclude={"curveballs"}).items():
        setattr(p, k, v.strip() if isinstance(v, str) else v)
    p.voice_speaker = resolve_speaker(body.voice_speaker)
    p.curveballs_json = json.dumps([c.strip()[:300] for c in body.curveballs if c.strip()], ensure_ascii=False)
    p.team = body.team or None


@router.get("")
def list_personas(user: User = Depends(manager), db: Session = Depends(get_db)):
    rows = [p for p in db.exec(select(Persona).order_by(Persona.created_at)).all() if _visible(p, user)]
    moods: dict[str, list[str]] = {}
    for pid, m in db.exec(select(PersonaImage.persona_id, PersonaImage.mood)).all():
        moods.setdefault(pid, []).append(m)
    return ok([persona_out(p, moods.get(p.id), user) for p in rows])


@router.get("/{pid}")
def get_persona(pid: str, user: User = Depends(manager), db: Session = Depends(get_db)):
    p = _load(db, pid, user)
    return ok(persona_out(p, _moods(db, p.id), user))


@router.post("")
def create_persona(body: PersonaIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    p = Persona(name=body.name, role=body.role, created_by=user.id)
    _apply(p, body, user)
    db.add(p)
    db.commit()
    return ok(persona_out(p, [], user), audit_ref=audit.emit(db, "PERSONA_CREATED", actor=user.id, target=p.id, detail=p.name))


@router.put("/{pid}")
def update_persona(pid: str, body: PersonaIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    p = _load(db, pid, user, edit=True)
    _apply(p, body, user)
    db.add(p)
    db.commit()
    return ok(persona_out(p, _moods(db, p.id), user), audit_ref=audit.emit(db, "PERSONA_UPDATED", actor=user.id, target=p.id))


@router.delete("/{pid}")
def delete_persona(pid: str, user: User = Depends(manager), db: Session = Depends(get_db)):
    p = _load(db, pid, user, edit=True)
    for s in db.exec(select(Scenario).where(Scenario.persona_id == p.id)).all():
        s.persona_id = None  # scenarios keep their copied persona text
        db.add(s)
    for img in db.exec(select(PersonaImage).where(PersonaImage.persona_id == p.id)).all():
        db.delete(img)
    db.flush()
    db.delete(p)
    db.commit()
    return ok({"deleted": pid}, audit_ref=audit.emit(db, "PERSONA_DELETED", actor=user.id, target=pid))


# ----------------------------------------------------------------------------- avatar
def _store(db: Session, pid: str, images: dict[str, bytes], source: str, replace_all: bool) -> None:
    existing = {i.mood: i for i in db.exec(select(PersonaImage).where(PersonaImage.persona_id == pid)).all()}
    if replace_all:
        for m, i in existing.items():
            if m not in images:
                db.delete(i)
    for m, data in images.items():
        img = existing.get(m) or PersonaImage(persona_id=pid, mood=m, data=data)
        img.data, img.source, img.content_type = data, source, "image/webp"
        db.add(img)


async def _generate(pid: str, use_upload: bool) -> None:
    with Session(engine) as db:
        p = db.get(Persona, pid)
        try:
            base: Optional[bytes] = None
            if use_upload and (n := db.get(PersonaImage, (pid, "neutral"))):
                base = n.data
            if base is None:
                base = await avatars.generate_base(p)
            images = await avatars.mood_set(base)
            p = db.get(Persona, pid)
            _store(db, pid, images, "uploaded+generated" if use_upload else "generated", replace_all=True)
            p.avatar_status, p.avatar_error = "ready", ("" if len(images) == len(MOODS)
                                                         else f"{len(MOODS) - len(images)} expressions could not be made; the neutral one is used instead")
            p.avatar_version += 1
            db.add(p)
            db.commit()
            audit.emit(db, "PERSONA_AVATAR_GENERATED", target=pid, detail=f"{len(images)} moods")
        except Exception as e:  # noqa: BLE001
            log.warning("avatar generation failed: %s", e)
            db.rollback()
            p = db.get(Persona, pid)
            p.avatar_status = "ready" if _moods(db, pid) else "failed"
            p.avatar_error = str(e)[:300] if isinstance(e, ValueError) else "Avatar generation failed. Try again, or upload a picture."
            db.add(p)
            db.commit()


@router.post("/{pid}/avatar/generate")
async def generate_avatar(pid: str, use_upload: bool = False, user: User = Depends(manager), db: Session = Depends(get_db)):
    """Generate a portrait (or, with use_upload, take the uploaded one) plus one expression per mood."""
    p = _load(db, pid, user, edit=True)
    if p.avatar_status == "generating":
        raise HTTPException(409, "Already generating")
    from ..config import settings
    if not settings.llm_enabled:
        raise HTTPException(503, {"code": "IMAGES_UNAVAILABLE", "message": "Generating avatars needs OPENAI_API_KEY. You can upload a picture instead."})
    if use_upload and not db.get(PersonaImage, (pid, "neutral")):
        raise HTTPException(400, "Upload a picture first")
    p.avatar_status, p.avatar_error = "generating", ""
    db.add(p)
    db.commit()
    audit.emit(db, "PERSONA_AVATAR_REQUESTED", actor=user.id, target=pid, detail="from upload" if use_upload else "generate")
    t = asyncio.create_task(_generate(pid, use_upload))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return ok(persona_out(p, _moods(db, pid), user))


@router.post("/{pid}/avatar/upload")
async def upload_avatar(pid: str, file: UploadFile = File(...), user: User = Depends(manager), db: Session = Depends(get_db)):
    """Use your own picture (e.g. a 3D character portrait). It becomes the neutral face; other moods are cleared
    until you generate expressions from it."""
    p = _load(db, pid, user, edit=True)
    if (file.content_type or "") not in avatars.UPLOAD_TYPES:
        raise HTTPException(400, "Upload a PNG, JPEG or WebP image")
    raw = await file.read(avatars.MAX_UPLOAD + 1)
    if len(raw) > avatars.MAX_UPLOAD:
        raise HTTPException(413, "Images can be up to 8 MB")
    try:
        data = avatars.normalise(raw)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _store(db, pid, {"neutral": data}, "uploaded", replace_all=True)
    p.avatar_status, p.avatar_error, p.avatar_version = "ready", "", p.avatar_version + 1
    db.add(p)
    db.commit()
    return ok(persona_out(p, _moods(db, pid), user), audit_ref=audit.emit(db, "PERSONA_AVATAR_UPLOADED", actor=user.id, target=pid))


@router.delete("/{pid}/avatar")
def delete_avatar(pid: str, user: User = Depends(manager), db: Session = Depends(get_db)):
    p = _load(db, pid, user, edit=True)
    _store(db, pid, {}, "", replace_all=True)
    p.avatar_status, p.avatar_error, p.avatar_version = "none", "", p.avatar_version + 1
    db.add(p)
    db.commit()
    return ok(persona_out(p, [], user))


@router.get("/{pid}/avatar/{mood}")
def avatar_image(pid: str, mood: str, db: Session = Depends(get_db)):
    """The picture for a mood (falls back to neutral). Public by unguessable id so <img> tags can load it;
    these are illustrated characters, not photos of users."""
    img = db.get(PersonaImage, (pid, mood if mood in MOODS else "neutral")) or db.get(PersonaImage, (pid, "neutral"))
    if not img:
        raise HTTPException(404, "No avatar")
    return Response(img.data, media_type=img.content_type,
                    headers={"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"})

"""Persona avatars: a stylised portrait per mood, generated with the OpenAI image API or uploaded.

The neutral portrait is generated (or uploaded) first; every other mood is an edit of it ("same character,
change only the expression"), which keeps the face, outfit and background consistent across moods.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
from typing import Optional

from PIL import Image, ImageOps

from ..config import settings
from ..models import Persona, PersonaImage
from .llm import MOODS, _openai

log = logging.getLogger("aalai.avatars")

SIZE = 512
STYLE = ("Stylised 3D animated-film character portrait, head and shoulders, centred, looking at the viewer, soft studio "
         "lighting, warm softly blurred office background, friendly family-film rendering, high detail, no text, no logos.")
EXPRESSION = {
    "neutral": "neutral, attentive, relaxed",
    "hostile": "angry and hostile: frowning hard, jaw set, leaning back, arms crossed",
    "frustrated": "frustrated and impatient: furrowed brow, slight eye-roll, hand raised in exasperation",
    "skeptical": "skeptical: one eyebrow raised, lips pressed, arms crossed",
    "curious": "curious: head slightly tilted, eyebrows raised, leaning in a little",
    "interested": "interested and engaged: gentle smile, nodding, open posture",
    "convinced": "pleased and convinced: warm broad smile, relaxed, open hands",
}
UPLOAD_TYPES = {"image/png", "image/jpeg", "image/webp"}
MAX_UPLOAD = 8 * 1024 * 1024


def normalise(raw: bytes) -> bytes:
    """Square-crop, resize to SIZE and store as WebP. Raises ValueError for anything that isn't an image."""
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:  # noqa: BLE001
        raise ValueError("That file is not a PNG, JPEG or WebP image.")
    if img.width * img.height > 40_000_000:
        raise ValueError("Image is too large.")
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = ImageOps.fit(img, (SIZE, SIZE), Image.LANCZOS, centering=(0.5, 0.35))
    out = io.BytesIO()
    img.save(out, "WEBP", quality=86, method=4)
    return out.getvalue()


def describe(p: Persona) -> str:
    look = p.appearance.strip() or f"a {p.role}"
    return f"Character: {p.name}, {p.role}. Appearance: {look}. Personality shows subtly: {p.personality[:200]}"


async def generate_base(p: Persona) -> bytes:
    if not settings.llm_enabled:
        raise ValueError("Generating avatars needs OPENAI_API_KEY. You can upload a picture instead.")
    r = await _openai().images.generate(model=settings.openai_image_model, size="1024x1024",
                                        quality=settings.openai_image_quality,
                                        prompt=f"{STYLE} {describe(p)} Expression: {EXPRESSION['neutral']}.")
    return base64.b64decode(r.data[0].b64_json)


async def edit_mood(base_png: bytes, mood: str) -> bytes:
    r = await _openai().images.edit(
        model=settings.openai_image_model, size="1024x1024", quality=settings.openai_image_quality,
        image=("base.png", io.BytesIO(base_png), "image/png"),
        prompt=("Same character, same face, hair, outfit, framing, art style, lighting and background. Change only the "
                f"facial expression and body language to: {EXPRESSION[mood]}."))
    return base64.b64decode(r.data[0].b64_json)


def to_png(raw: bytes) -> bytes:
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img = ImageOps.fit(img, (1024, 1024), Image.LANCZOS, centering=(0.5, 0.35))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


async def mood_set(base: bytes, moods: Optional[list[str]] = None, concurrency: int = 3) -> dict[str, bytes]:
    """Edits of `base` for each mood (neutral is `base` itself). Moods that fail are skipped (neutral is used)."""
    moods = [m for m in (moods or MOODS) if m != "neutral"]
    png = to_png(base)
    sem = asyncio.Semaphore(concurrency)
    out: dict[str, bytes] = {"neutral": normalise(base)}

    async def one(m: str) -> None:
        async with sem:
            try:
                out[m] = normalise(await edit_mood(png, m))
            except Exception as e:  # noqa: BLE001
                log.warning("avatar mood %s failed: %s", m, e)

    await asyncio.gather(*(one(m) for m in moods))
    return out


def avatar_versions(persona_ids) -> dict[str, int]:
    """persona id -> avatar_version, for the given personas that have a picture (so the UI only asks for those)."""
    ids = [i for i in set(persona_ids) if i]
    if not ids:
        return {}
    from sqlmodel import Session, select
    from ..db import engine
    with Session(engine) as db:
        rows = db.exec(select(Persona.id, Persona.avatar_version).join(PersonaImage, PersonaImage.persona_id == Persona.id)
                       .where(PersonaImage.mood == "neutral", Persona.id.in_(ids))).all()
    return {pid: v for pid, v in rows}

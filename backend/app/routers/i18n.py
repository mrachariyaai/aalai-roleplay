"""UI translation: the frontend sends English strings, gets them back in the learner's language.

Translations are produced once by OpenAI and stored in the database, so every later request for the
same string and language is served from the cache.
"""
import asyncio
import hashlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..config import LANGUAGES, settings
from ..db import get_db
from ..security import current_user
from ..models import Translation, User
from ..responses import ok
from ..services import llm

router = APIRouter(prefix="/api/v1/i18n", tags=["i18n"])

MAX_STRINGS = 400
MAX_CHARS = 400
CHUNK = 60


class TranslateIn(BaseModel):
    language: str
    strings: list[str] = Field(default_factory=list)


def _key(language: str, src: str) -> str:
    return f"{language}:{hashlib.sha1(src.encode()).hexdigest()}"


@router.get("/languages")
def languages() -> dict[str, Any]:
    return ok(LANGUAGES)


@router.post("/translate")
async def translate(body: TranslateIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Translate UI strings (cached). Unknown languages and English return the input unchanged."""
    if body.language not in LANGUAGES:
        raise HTTPException(400, f"Unsupported language '{body.language}'")
    strings = list(dict.fromkeys(s for s in body.strings if isinstance(s, str) and s.strip()))
    if len(strings) > MAX_STRINGS or any(len(s) > MAX_CHARS for s in strings):
        raise HTTPException(413, f"At most {MAX_STRINGS} strings of {MAX_CHARS} characters per request")
    if body.language.startswith("en"):
        return ok({"language": body.language, "strings": {s: s for s in strings}})

    keys = {s: _key(body.language, s) for s in strings}
    rows = db.exec(select(Translation).where(Translation.id.in_(list(keys.values())))).all() if keys else []
    found = {r.source: r.text for r in rows}
    missing = [s for s in strings if s not in found]
    if missing and settings.llm_enabled:
        chunks = [missing[i:i + CHUNK] for i in range(0, len(missing), CHUNK)]
        try:
            results = await asyncio.gather(*(llm.translate_texts(c, body.language) for c in chunks))
        except Exception:  # noqa: BLE001  (fall back to English rather than break the UI)
            results = [c for c in chunks]
        for chunk, out in zip(chunks, results):
            for src, dst in zip(chunk, out):
                if dst and dst != src:
                    found[src] = dst
                    db.merge(Translation(id=keys[src], language=body.language, source=src, text=dst))
        db.commit()
    return ok({"language": body.language, "strings": {s: found.get(s, s) for s in strings}})

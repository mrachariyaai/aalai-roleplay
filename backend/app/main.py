"""AALAI Roleplay — AI roleplay simulation platform (OpenAI + Sarvam STT/TTS)."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from .config import settings
from .db import engine, init_db
from .routers import (analytics, assignments, auth, calls, certificates, i18n, identity, live, lms, notifications, paths,
                      personas, engagement, compliance, privacy, reviews, saml, scenarios, scim, sessions, sso)
from .seed import seed, seed_compliance, seed_personas

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Create tables and seed demo content on startup."""
    init_db()
    if settings.seed_demo:
        with Session(engine) as db:
            seed(db)
            seed_personas(db)
            seed_compliance(db)
    task = asyncio.create_task(_retention_loop()) if settings.retention_interval_hours > 0 else None
    yield
    if task:
        task.cancel()


async def _retention_loop() -> None:
    """Apply the retention policy periodically (first run a minute after start-up)."""
    from .services.retention import run_purge
    delay = 60.0
    while True:
        await asyncio.sleep(delay)
        delay = settings.retention_interval_hours * 3600
        try:
            with Session(engine) as db:
                r = run_purge(db, dry_run=False)
            if any(r["counts"].values()):
                logging.getLogger("retention").info("retention purge: %s", r["counts"])
        except Exception:  # noqa: BLE001 - never let the scheduler die
            logging.getLogger("retention").exception("retention purge failed")


app = FastAPI(title="AALAI Roleplay API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    """Standard AALAI error envelope."""
    detail = exc.detail
    if isinstance(detail, dict):
        code, message = detail.get("code", "ERROR"), detail.get("message", "")
    else:
        code = {400: "BAD_REQUEST", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND",
                409: "CONFLICT", 413: "TOO_LARGE", 503: "UNAVAILABLE"}.get(exc.status_code, "ERROR")
        message = str(detail)
    return JSONResponse(status_code=exc.status_code, content={"status": "error", "code": code, "message": message})


app.add_exception_handler(scim.ScimError, scim.scim_error_response)  # SCIM clients expect RFC 7644 error bodies


for r in (auth.router, scenarios.router, sessions.router, live.router, analytics.router, assignments.router, i18n.router,
          certificates.router, lms.router, sso.router, saml.router, identity.router, scim.router,
          reviews.router, notifications.router, paths.router, calls.router, personas.router, engagement.router, compliance.router,
          privacy.router):
    app.include_router(r)


@app.get("/api/v1/health")
def health():
    """Liveness + provider status."""
    return {"status": "ok", "llm": "openai" if settings.llm_enabled else "mock",
            "voice": settings.voice_provider if settings.live_voice_enabled else "browser-fallback",
            "live_voice": settings.live_voice_enabled}


# Serve the built React app (frontend/dist) from the same origin in production.
_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        """SPA fallback to index.html."""
        f = (_dist / path).resolve()
        safe = f.is_relative_to(_dist.resolve()) and f.is_file()
        return FileResponse(f if path and safe else _dist / "index.html")

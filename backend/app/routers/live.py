"""WebSocket endpoint for live, hands-free voice roleplay with barge-in.

Client -> server: binary frames = 16 kHz mono PCM16 LE mic audio (~100 ms each);
                  JSON {"type": "barge_in"} | {"type": "playback", "state": "started"|"ended"} | {"type": "text", "text": ...}
Server -> client: JSON ready | vad | transcript | learner_final | persona_delta | audio | latency |
                  interrupt | persona_done | error
"""
from __future__ import annotations

import asyncio
import json
import logging

import jwt
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlmodel import Session

from .. import audit
from ..config import settings
from ..db import engine
from ..models import RoleplaySession, User
from ..services import voice
from ..services.live import LiveConversation
from .sessions import _scenario_for

log = logging.getLogger("aalai.live.ws")
router = APIRouter(tags=["live"])


async def _reject(ws: WebSocket, code: str, message: str) -> None:
    await ws.send_json({"type": "error", "code": code, "message": message})
    await ws.close(code=4000)


@router.websocket("/api/v1/sessions/{session_id}/live")
async def live(ws: WebSocket, session_id: str, token: str = Query(...)):
    """Stream mic audio in, persona text + audio out. Auth via ?token= (browsers cannot set WS headers)."""
    await ws.accept()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return await _reject(ws, "UNAUTHORIZED", "Invalid or expired token")
    with Session(engine, expire_on_commit=False) as db:
        user = db.get(User, payload.get("sub"))
        rs = db.get(RoleplaySession, session_id)
        if not user or not user.active or user.deleted or not rs or rs.user_id != user.id:
            return await _reject(ws, "FORBIDDEN", "Not permitted to access this session")
        if rs.status != "ACTIVE":
            return await _reject(ws, "CONFLICT", f"Session is {rs.status}")
        provider = settings.voice_provider
        if provider == "browser":
            return await _reject(ws, "VOICE_UNAVAILABLE", "Live voice needs SARVAM_API_KEY or OPENAI_API_KEY on the server")
        scenario = _scenario_for(db, rs)
        audit.emit(db, "LIVE_VOICE_STARTED", actor=user.id, target=scenario.id, session_id=rs.id)

    lock = asyncio.Lock()

    async def send(msg: dict) -> None:
        async with lock:
            await ws.send_json(msg)

    stt = voice.make_stt(provider, rs.language, rs.code_mix)
    try:
        await stt.connect()
    except Exception as e:  # noqa: BLE001
        return await _reject(ws, "STT_UNAVAILABLE", str(e))

    conv = LiveConversation(rs.id, user.id, scenario, rs.language, send, stt, twist=rs.curveball or "",
                            voice_provider=provider, mood=rs.persona_mood or "neutral")
    await conv.start()
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                await conv.on_audio(msg["bytes"])
            elif msg.get("text"):
                try:
                    await conv.on_client_message(json.loads(msg["text"]))
                except json.JSONDecodeError:
                    continue
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.exception("Live session error")
    finally:
        await conv.close()

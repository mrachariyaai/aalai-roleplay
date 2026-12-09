"""Audit trail emission."""
from __future__ import annotations

from typing import Optional

from sqlmodel import Session

from .models import AuditEvent


def emit(
    db: Session,
    event_type: str,
    actor: Optional[str] = None,
    target: Optional[str] = None,
    session_id: Optional[str] = None,
    outcome: str = "SUCCESS",
    detail: str = "",
    commit: bool = True,
) -> str:
    """Persist an audit event and return its reference id (aud_...)."""
    ev = AuditEvent(
        event_type=event_type, actor=actor, target=target,
        session_id=session_id, outcome=outcome, detail=detail[:1000],
    )
    db.add(ev)
    if commit:
        db.commit()
    return ev.id

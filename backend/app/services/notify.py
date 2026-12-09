"""In-app notifications (the bell). Callers commit."""
from __future__ import annotations

from sqlmodel import Session

from ..models import Notification


def notify(db: Session, user_id: str, kind: str, title: str, body: str = "", link: str = "") -> Notification:
    n = Notification(user_id=user_id, kind=kind, title=title[:200], body=body[:500], link=link[:300])
    db.add(n)
    return n

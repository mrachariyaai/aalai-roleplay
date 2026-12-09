"""In-app notifications for the signed-in user."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, func, select

from ..db import get_db
from ..models import Notification, User
from ..responses import ok
from ..security import current_user

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


def _out(n: Notification) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link, "read": n.read,
            "created_at": n.created_at.isoformat()}


@router.get("")
def list_notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.exec(select(Notification).where(Notification.user_id == user.id)
                   .order_by(Notification.created_at.desc()).limit(50)).all()
    unread = db.exec(select(func.count()).select_from(Notification)
                     .where(Notification.user_id == user.id, Notification.read == False)).one()  # noqa: E712
    return ok({"unread": unread, "items": [_out(n) for n in rows]})


@router.post("/{nid}/read")
def mark_read(nid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, nid)
    if not n or n.user_id != user.id:
        raise HTTPException(404, "Notification not found")
    n.read = True
    db.add(n)
    db.commit()
    return ok(_out(n))


@router.post("/read-all")
def mark_all_read(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.exec(select(Notification).where(Notification.user_id == user.id, Notification.read == False)).all()  # noqa: E712
    for n in rows:
        n.read = True
        db.add(n)
    db.commit()
    return ok({"updated": len(rows)})

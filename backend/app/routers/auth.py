"""Authentication and user management."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import audit
from ..config import LANGUAGES, settings
from ..db import get_db
from ..models import Role, User
from ..responses import ok
from ..security import create_token, current_user, hash_password, require_role, verify_password

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: str
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=6)
    team: str = "General"
    preferred_language: str = "en-IN"


class LoginIn(BaseModel):
    email: str
    password: str


class UserUpdateIn(BaseModel):
    role: Optional[str] = None
    team: Optional[str] = None
    name: Optional[str] = None
    preferred_language: Optional[str] = None
    active: Optional[bool] = None


def public_user(u: User) -> dict:
    """User fields safe to return to clients."""
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "team": u.team,
            "preferred_language": u.preferred_language, "created_at": u.created_at.isoformat(),
            "active": u.active, "scim_managed": u.scim_managed}


@router.post("/register")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    """Self-service sign-up. New accounts are always learners; admins promote roles."""
    if not settings.password_login:
        raise HTTPException(403, {"code": "SSO_REQUIRED", "message": "Sign up with your organisation's single sign-on."})
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "Invalid email")
    if db.exec(select(User).where(User.email == email)).first():
        raise HTTPException(409, "Email already registered")
    u = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password),
             team=body.team.strip() or "General", preferred_language=body.preferred_language)
    db.add(u)
    db.commit()
    ref = audit.emit(db, "USER_REGISTERED", actor=u.id, target=u.id)
    return ok({"token": create_token(u), "user": public_user(u)}, audit_ref=ref)


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    """Exchange credentials for a JWT."""
    u = db.exec(select(User).where(User.email == body.email.strip().lower())).first()
    if not u or not u.password_hash or not verify_password(body.password, u.password_hash):
        audit.emit(db, "LOGIN", target=body.email.strip().lower(), outcome="FAILURE")
        raise HTTPException(401, "Invalid email or password")
    if not u.active or u.deleted:
        audit.emit(db, "LOGIN", actor=u.id, target=u.id, outcome="DEACTIVATED")
        raise HTTPException(403, {"code": "ACCOUNT_DEACTIVATED", "message": "This account has been deactivated."})
    if not settings.password_login and u.role != Role.ADMIN:  # admins keep password access as break-glass
        audit.emit(db, "LOGIN", actor=u.id, target=u.id, outcome="SSO_REQUIRED")
        raise HTTPException(403, {"code": "SSO_REQUIRED", "message": "Use your organisation's single sign-on."})
    audit.emit(db, "LOGIN", actor=u.id, target=u.id)
    return ok({"token": create_token(u), "user": public_user(u)})


@router.get("/me")
def me(user: User = Depends(current_user)):
    """Current user profile."""
    return ok(public_user(user))


@router.patch("/me")
def update_me(body: UserUpdateIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Update own name / language (not role or team)."""
    if body.name:
        user.name = body.name
    if body.preferred_language:
        if body.preferred_language not in LANGUAGES:
            raise HTTPException(400, f"Unsupported language '{body.preferred_language}'")
        user.preferred_language = body.preferred_language
    db.add(user)
    db.commit()
    return ok(public_user(user), audit_ref=audit.emit(db, "PROFILE_UPDATED", actor=user.id, target=user.id))


@router.get("/users")
def list_users(user: User = Depends(require_role(Role.MANAGER, Role.ADMIN)), db: Session = Depends(get_db)):
    """Managers see their team; admins see everyone."""
    q = select(User).where(User.deleted == False)  # noqa: E712
    if user.role == Role.MANAGER:
        q = q.where(User.team == user.team)
    return ok([public_user(u) for u in db.exec(q.order_by(User.name)).all()])


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdateIn, admin: User = Depends(require_role(Role.ADMIN)),
                db: Session = Depends(get_db)):
    """Admin: change a user's role / team."""
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if body.role:
        if body.role not in Role.ALL:
            raise HTTPException(400, "Invalid role")
        u.role = body.role
    if body.team:
        u.team = body.team
    if body.name:
        u.name = body.name
    if body.active is not None:
        if u.id == admin.id and not body.active:
            raise HTTPException(400, "You cannot deactivate your own account")
        u.active = body.active
    db.add(u)
    db.commit()
    ref = audit.emit(db, "USER_UPDATED", actor=admin.id, target=u.id, detail=body.model_dump_json(exclude_none=True))
    return ok(public_user(u), audit_ref=ref)

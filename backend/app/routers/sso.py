"""Single sign-on with OpenID Connect.

Browser flow:  /auth/sso/{provider}/start  →  identity provider  →  /auth/sso/{provider}/callback
→ redirect to /sso/callback#ticket=…  →  the app POSTs the one-time ticket to /auth/sso/exchange for a token.
The session token never appears in a URL, and the PKCE/state/nonce values travel in a signed, HttpOnly cookie.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from typing import Optional
from urllib.parse import quote, urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from .. import audit
from ..config import settings
from ..db import get_db
from ..models import Role, SsoTicket, User, UserIdentity, utcnow
from ..responses import ok
from ..security import create_token
from ..services import oidc
from .auth import public_user

router = APIRouter(prefix="/api/v1/auth/sso", tags=["sso"])
COOKIE = "aalai_sso"
COOKIE_PATH = "/api/v1/auth/sso"
FLOW_TTL = 600
TICKET_TTL = 60


def providers() -> dict[str, oidc.Provider]:
    return oidc.load_providers()


def _provider(pid: str) -> oidc.Provider:
    p = providers().get(pid)
    if not p:
        raise HTTPException(404, "Unknown sign-in provider")
    return p


def _base(request: Request) -> str:
    return settings.public_base_url or str(request.base_url).rstrip("/")


def _redirect_uri(request: Request, pid: str) -> str:
    return f"{_base(request)}/api/v1/auth/sso/{pid}/callback"


def _safe_next(path: Optional[str]) -> str:
    """Only same-site relative paths (no //host, no backslashes) — prevents open redirects."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path or "\n" in path:
        return "/"
    return path[:500]


def _fail(request: Request, code: str, message: str, popup: bool = False) -> RedirectResponse:
    q = urlencode({"sso_error": code, "message": message[:200], **({"popup": "1"} if popup else {})})
    r = RedirectResponse(f"{_base(request)}/sso/callback?{q}", status_code=302)
    r.delete_cookie(COOKIE, path=COOKIE_PATH)
    return r


@router.get("/providers")
def list_providers():
    """Public: which sign-in buttons to show on the login page."""
    return ok({"providers": [{"id": p.id, "label": p.label} for p in providers().values()],
               "password_login": settings.password_login})


@router.get("/{pid}/start")
async def start(pid: str, request: Request, next: Optional[str] = None, popup: bool = False):
    p = _provider(pid)
    flow = oidc.new_flow()
    try:
        url = await oidc.authorize_url(p, _redirect_uri(request, pid), flow)
    except oidc.SSOError as e:
        return _fail(request, e.code, e.message, popup)
    payload = {"p": pid, "s": flow["state"], "n": flow["nonce"], "v": flow["verifier"], "next": _safe_next(next),
               "popup": popup, "exp": utcnow() + timedelta(seconds=FLOW_TTL)}
    r = RedirectResponse(url, status_code=302)
    r.set_cookie(COOKIE, jwt.encode(payload, settings.secret_key, algorithm="HS256"), max_age=FLOW_TTL, path=COOKIE_PATH,
                 httponly=True, samesite="lax", secure=_base(request).startswith("https://"))
    return r


@router.get("/{pid}/callback")
async def callback(pid: str, request: Request, code: Optional[str] = None, state: Optional[str] = None,
                   error: Optional[str] = None, error_description: Optional[str] = None,
                   db: Session = Depends(get_db)):
    p = _provider(pid)
    try:
        flow = jwt.decode(request.cookies.get(COOKIE, ""), settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return _fail(request, "session_expired", "Your sign-in took too long or started in another browser. Please try again.")
    popup = bool(flow.get("popup"))
    if error:
        audit.emit(db, "SSO_LOGIN", target=pid, outcome="FAILURE", detail=f"idp error {error}: {error_description or ''}")
        return _fail(request, "idp_error", error_description or "The identity provider cancelled the sign-in.", popup)
    if flow.get("p") != pid or not state or not code or not secrets.compare_digest(state, flow.get("s", "")):
        audit.emit(db, "SSO_LOGIN", target=pid, outcome="FAILURE", detail="state mismatch")
        return _fail(request, "invalid_state", "Sign-in could not be verified. Please try again.", popup)
    try:
        tokens = await oidc.exchange_code(p, code, _redirect_uri(request, pid), flow["v"])
        claims = await oidc.validate_id_token(p, tokens["id_token"], flow["n"])
        user = _resolve_user(db, p, claims)
    except oidc.SSOError as e:
        audit.emit(db, "SSO_LOGIN", target=pid, outcome="FAILURE", detail=f"{e.code}: {e.message}")
        return _fail(request, e.code, e.message, popup)

    ticket = secrets.token_urlsafe(32)
    db.add(SsoTicket(id=hashlib.sha256(ticket.encode()).hexdigest(), user_id=user.id, provider=pid,
                     next_path=flow.get("next", "/"), expires_at=utcnow() + timedelta(seconds=TICKET_TTL)))
    db.commit()
    audit.emit(db, "SSO_LOGIN", actor=user.id, target=user.id, detail=f"provider={pid}")
    r = RedirectResponse(f"{_base(request)}/sso/callback{'?popup=1' if popup else ''}#ticket={quote(ticket)}", status_code=302)
    r.delete_cookie(COOKIE, path=COOKIE_PATH)
    return r


def _resolve_user(db: Session, p: oidc.Provider, claims: dict) -> User:
    """Find the linked account, link by verified email, or create one (just-in-time provisioning)."""
    sub, email = str(claims["sub"]), oidc.email_of(claims)
    if p.allowed_domains and email.rsplit("@", 1)[-1] not in p.allowed_domains:
        raise oidc.SSOError("domain_not_allowed", "Your organisation's accounts are not allowed to sign in here.")
    role = oidc.role_for(p, claims)
    ident = db.exec(select(UserIdentity).where(UserIdentity.provider == p.id, UserIdentity.subject == sub)).first()
    user = db.get(User, ident.user_id) if ident else None

    if user is None:
        if not email or "@" not in email:
            raise oidc.SSOError("no_email", "The identity provider did not share an email address.")
        user = db.exec(select(User).where(User.email == email)).first()
        if user is not None:
            if not oidc.email_verified(p, claims):
                raise oidc.SSOError("email_not_verified",
                                    "An account with this email exists, but the identity provider did not confirm the email.")
            audit.emit(db, "SSO_LINKED", actor=user.id, target=user.id, detail=f"provider={p.id}", commit=False)
        elif p.auto_provision:
            team = str(claims.get(p.team_claim) or "").strip()[:60] if p.team_claim else ""
            name = str(claims.get("name") or " ".join(x for x in (claims.get("given_name"), claims.get("family_name")) if x)
                       or email.split("@")[0])[:100]
            user = User(email=email, name=name, password_hash="", role=role or Role.LEARNER,
                        team=team or p.default_team)
            db.add(user)
            db.flush()
            audit.emit(db, "USER_PROVISIONED", actor=user.id, target=user.id, detail=f"provider={p.id}", commit=False)
        else:
            raise oidc.SSOError("no_account", "You don't have an account yet. Ask your manager to invite you.")
        ident = UserIdentity(user_id=user.id, provider=p.id, subject=sub, email=email)

    if role and user.role != role:  # the IdP's groups are the source of truth for roles
        audit.emit(db, "ROLE_SYNCED", actor=user.id, target=user.id, detail=f"{user.role}->{role} via {p.id}", commit=False)
        user.role = role
    if p.team_claim and claims.get(p.team_claim):
        user.team = str(claims[p.team_claim]).strip()[:60] or user.team
    ident.last_login_at, ident.email = utcnow(), email or ident.email
    db.add(user)
    db.add(ident)
    db.commit()
    return user


class ExchangeIn(BaseModel):
    ticket: str


@router.post("/exchange")
def exchange(body: ExchangeIn, db: Session = Depends(get_db)):
    """Trade the one-time ticket from the callback redirect for a session token."""
    t = db.get(SsoTicket, hashlib.sha256(body.ticket.encode()).hexdigest())
    if not t or t.used or t.expires_at.replace(tzinfo=utcnow().tzinfo) < utcnow():
        raise HTTPException(400, {"code": "INVALID_TICKET", "message": "This sign-in link has expired. Please sign in again."})
    t.used = True
    db.add(t)
    db.commit()
    user = db.get(User, t.user_id)
    if not user:
        raise HTTPException(400, {"code": "INVALID_TICKET", "message": "Account not found."})
    return ok({"token": create_token(user), "user": public_user(user), "next": t.next_path, "provider": t.provider})

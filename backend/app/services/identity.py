"""Shared account resolution for single sign-on (OIDC and SAML).

Given who the identity provider says the person is, find the linked account, link an existing account
by verified email, or create one (just-in-time), applying the provider's domain, role and team policy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlmodel import Session, select

from .. import audit
from ..models import Role, User, UserIdentity, utcnow


class SignInError(Exception):
    """A sign-in failure with a short code and a message safe to show the user."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Policy:
    allowed_domains: list[str] = field(default_factory=list)
    auto_provision: bool = True
    default_team: str = "General"
    admin_groups: list[str] = field(default_factory=list)
    manager_groups: list[str] = field(default_factory=list)

    def role_for(self, groups: set[str]) -> Optional[str]:
        """Role from IdP groups, or None when the provider does not map roles."""
        if not (self.admin_groups or self.manager_groups):
            return None
        if groups & set(self.admin_groups):
            return Role.ADMIN
        if groups & set(self.manager_groups):
            return Role.MANAGER
        return Role.LEARNER


@dataclass
class Profile:
    provider: str
    subject: str
    email: str
    email_verified: bool
    name: str = ""
    team: str = ""
    groups: set[str] = field(default_factory=set)


def resolve_user(db: Session, policy: Policy, p: Profile) -> User:
    email = p.email.strip().lower()
    if policy.allowed_domains and email.rsplit("@", 1)[-1] not in policy.allowed_domains:
        raise SignInError("domain_not_allowed", "Your organisation's accounts are not allowed to sign in here.")
    role = policy.role_for(p.groups)
    ident = db.exec(select(UserIdentity).where(UserIdentity.provider == p.provider,
                                               UserIdentity.subject == p.subject)).first()
    user = db.get(User, ident.user_id) if ident else None

    if user is None:
        if not email or "@" not in email:
            raise SignInError("no_email", "The identity provider did not share an email address.")
        user = db.exec(select(User).where(User.email == email)).first()
        if user is not None:
            if not p.email_verified:
                raise SignInError("email_not_verified",
                                  "An account with this email exists, but the identity provider did not confirm the email.")
            audit.emit(db, "SSO_LINKED", actor=user.id, target=user.id, detail=f"provider={p.provider}", commit=False)
        elif policy.auto_provision:
            user = User(email=email, name=(p.name or email.split("@")[0])[:100], password_hash="",
                        role=role or Role.LEARNER, team=(p.team or policy.default_team)[:60])
            db.add(user)
            db.flush()
            audit.emit(db, "USER_PROVISIONED", actor=user.id, target=user.id, detail=f"provider={p.provider}", commit=False)
        else:
            raise SignInError("no_account", "You don't have an account yet. Ask your manager to invite you.")
        ident = UserIdentity(user_id=user.id, provider=p.provider, subject=p.subject, email=email)

    if not user.active or user.deleted:
        raise SignInError("account_disabled", "This account has been deactivated.")
    if role and user.role != role:  # the IdP's groups are the source of truth for roles
        audit.emit(db, "ROLE_SYNCED", actor=user.id, target=user.id, detail=f"{user.role}->{role} via {p.provider}", commit=False)
        user.role = role
    if p.team:
        user.team = p.team.strip()[:60] or user.team
    ident.last_login_at, ident.email = utcnow(), email or ident.email
    db.add(user)
    db.add(ident)
    db.commit()
    return user

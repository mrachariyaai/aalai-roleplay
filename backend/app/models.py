"""Database models (SQLModel). SQLite by default, PostgreSQL-ready via DATABASE_URL."""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """Timezone-aware UTC now."""
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Prefixed random id, e.g. sess_8f3k2..."""
    return f"{prefix}_{secrets.token_hex(8)}"


class Role:
    """Platform roles enforced by the role engine."""

    LEARNER = "learner"
    MANAGER = "manager"
    ADMIN = "admin"
    ALL = (LEARNER, MANAGER, ADMIN)


class User(SQLModel, table=True):
    """A platform user (learner, manager or admin)."""

    id: str = Field(default_factory=lambda: new_id("usr"), primary_key=True)
    email: str = Field(index=True, unique=True)
    name: str
    password_hash: str
    role: str = Field(default=Role.LEARNER, index=True)
    team: str = Field(default="General", index=True)
    preferred_language: str = "en-IN"
    created_at: datetime = Field(default_factory=utcnow)
    # Provisioning: deactivated accounts cannot sign in; SCIM-managed accounts are owned by the identity provider.
    active: bool = True
    external_id: Optional[str] = Field(default=None, index=True)
    scim_managed: bool = False
    deleted: bool = False  # removed via SCIM: hidden from SCIM, kept for audit history
    weekly_goal: int = 3  # practice sessions per week the learner aims for
    leaderboard_opt_in: bool = False  # shown on leaderboards only when they choose to be
    legal_hold: bool = False  # nothing of theirs is purged or erased while set
    erased_at: Optional[datetime] = None  # personal data erased on request (account kept anonymised)


class Scenario(SQLModel, table=True):
    """A roleplay simulation: the AI persona, the learner's goal and the scoring rubric."""

    id: str = Field(default_factory=lambda: new_id("scn"), primary_key=True)
    title: str
    category: str = Field(index=True)  # sales, customer_service, interview, leadership, healthcare, collections...
    difficulty: str = "medium"  # easy | medium | hard
    language: str = "en-IN"
    description: str = ""
    learner_role: str = ""  # who the learner plays
    learner_objective: str = ""  # what success looks like
    persona_name: str
    persona_role: str
    persona_personality: str = ""
    persona_background: str = ""
    persona_hidden_goals: str = ""  # objections / secrets the persona reveals only if probed well
    opening_line: str = ""
    voice_speaker: str = "priya"
    voice_pace: float = 1.0
    rubric_json: str = "[]"  # [{"name","description","weight"}]
    max_turns: int = 20
    duration_minutes: int = 10
    tags: str = ""
    is_published: bool = True
    created_by: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    # A learner's personal practice scenario (e.g. generated from one of their real calls): hidden from the library.
    private_to: Optional[str] = Field(default=None, index=True)
    persona_id: Optional[str] = Field(default=None, index=True)  # library persona: supplies the avatar
    curveballs_json: str = "[]"  # twists; one may be drawn at random per attempt
    compliance_json: str = "{}"  # {"framework", "live_alerts", "rules": [...]} — see services/compliance.py

    @property
    def curveballs(self) -> list[str]:
        try:
            return [str(x) for x in json.loads(self.curveballs_json or "[]") if str(x).strip()]
        except json.JSONDecodeError:
            return []

    @property
    def compliance(self) -> dict:
        try:
            c = json.loads(getattr(self, "compliance_json", None) or "{}")
            return c if isinstance(c, dict) else {}
        except json.JSONDecodeError:
            return {}

    @property
    def rubric(self) -> list[dict[str, Any]]:
        """Parsed rubric criteria."""
        try:
            return json.loads(self.rubric_json or "[]")
        except json.JSONDecodeError:
            return []


class RoleplaySession(SQLModel, table=True):
    """A lifecycle-bound practice session between a learner and an AI persona."""

    id: str = Field(default_factory=lambda: new_id("sess"), primary_key=True)
    user_id: str = Field(index=True, foreign_key="user.id")
    scenario_id: str = Field(index=True, foreign_key="scenario.id")
    assignment_id: Optional[str] = Field(default=None, foreign_key="assignment.id")
    status: str = Field(default="ACTIVE", index=True)  # ACTIVE | COMPLETED | ABANDONED
    language: str = "en-IN"
    consent_transcript: bool = False
    persona_mood: str = "neutral"
    hints_used: int = 0
    focus: Optional[str] = None  # competency the learner chose to practise this attempt
    code_mix: bool = False  # learner speaks code-mixed (e.g. Hinglish) -> codemix transcription
    curveball: Optional[str] = None  # twist drawn for this attempt (revealed in the report)
    compliance_status: Optional[str] = Field(default=None, index=True)  # pass | flagged | fail (compliance scenarios only)
    legal_hold: bool = False  # exempt from retention purges
    transcript_purged_at: Optional[datetime] = None  # transcript + quotes removed by the retention policy
    started_at: datetime = Field(default_factory=utcnow)
    ended_at: Optional[datetime] = None
    overall_score: Optional[float] = None
    evaluation_json: Optional[str] = None
    metrics_json: Optional[str] = None


class Turn(SQLModel, table=True):
    """A single utterance in a session."""

    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: str = Field(index=True, foreign_key="roleplaysession.id")
    speaker: str  # learner | persona
    text: str
    mood: Optional[str] = None
    audio_ms: Optional[int] = None
    created_at: datetime = Field(default_factory=utcnow)


class Assignment(SQLModel, table=True):
    """A manager assigning a scenario to a learner with a target score."""

    id: str = Field(default_factory=lambda: new_id("asg"), primary_key=True)
    scenario_id: str = Field(foreign_key="scenario.id")
    learner_id: str = Field(index=True, foreign_key="user.id")
    assigned_by: str = Field(foreign_key="user.id")
    due_date: Optional[datetime] = None
    min_score: int = 70
    status: str = "PENDING"  # PENDING | IN_PROGRESS | PASSED | ATTEMPTED
    note: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class AuditEvent(SQLModel, table=True):
    """Immutable audit trail entry for every significant state change."""

    id: str = Field(default_factory=lambda: new_id("aud"), primary_key=True)
    event_type: str = Field(index=True)
    actor: Optional[str] = None
    target: Optional[str] = None
    session_id: Optional[str] = None
    outcome: str = "SUCCESS"
    detail: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class Translation(SQLModel, table=True):
    """Persistent cache of machine-translated UI strings (source text hash + language)."""

    id: str = Field(primary_key=True)  # f"{language}:{sha1(source)}"
    language: str = Field(index=True)
    source: str
    text: str
    created_at: datetime = Field(default_factory=utcnow)


class Certificate(SQLModel, table=True):
    """Proof that a learner passed a scenario. One per learner and scenario; upgraded when they score higher."""

    id: str = Field(default_factory=lambda: new_id("cert"), primary_key=True)
    code: str = Field(index=True, unique=True)  # public verification code, e.g. AALAI-7KQ2-M9XD
    user_id: str = Field(index=True, foreign_key="user.id")
    scenario_id: str = Field(index=True, foreign_key="scenario.id")
    session_id: Optional[str] = Field(default=None, foreign_key="roleplaysession.id")  # cleared if the learner deletes it
    score: float
    level: str
    pass_mark: int = 70
    competencies_json: str = "{}"
    issued_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    revoked: bool = False
    revoked_reason: str = ""
    # Set for a learning-path certificate (scenario_id is then the path's final step).
    path_id: Optional[str] = Field(default=None, index=True)


class UserIdentity(SQLModel, table=True):
    """Links a user to an account at an SSO identity provider (provider + subject is unique)."""

    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_identity_provider_subject"),)

    id: str = Field(default_factory=lambda: new_id("idn"), primary_key=True)
    user_id: str = Field(index=True, foreign_key="user.id")
    provider: str = Field(index=True)
    subject: str = Field(index=True)
    email: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    last_login_at: datetime = Field(default_factory=utcnow)


class SsoTicket(SQLModel, table=True):
    """One-time, 60-second ticket the browser trades for a session token after SSO (stored hashed)."""

    id: str = Field(primary_key=True)  # sha256 of the ticket
    user_id: str = Field(foreign_key="user.id")
    provider: str
    next_path: str = "/"
    expires_at: datetime
    used: bool = False


class SamlRequest(SQLModel, table=True):
    """An outstanding SAML AuthnRequest; the IdP's response must answer one of these (InResponseTo)."""

    id: str = Field(primary_key=True)
    provider: str
    next_path: str = "/"
    popup: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    used: bool = False


class SamlReplay(SQLModel, table=True):
    """Assertion ids already accepted, so a captured SAML response cannot be posted twice."""

    id: str = Field(primary_key=True)  # f"{provider}:{assertion id}"
    expires_at: datetime


class ScimToken(SQLModel, table=True):
    """Bearer token an identity provider uses for SCIM provisioning (only the hash is stored)."""

    id: str = Field(default_factory=lambda: new_id("scimtok"), primary_key=True)
    name: str
    token_hash: str = Field(index=True, unique=True)
    prefix: str  # first characters, to tell tokens apart in the UI
    created_by: str
    created_at: datetime = Field(default_factory=utcnow)
    last_used_at: Optional[datetime] = None
    revoked: bool = False


class ScimGroup(SQLModel, table=True):
    """A group pushed by the identity provider; mapped to roles via SCIM_ADMIN_GROUPS / SCIM_MANAGER_GROUPS."""

    id: str = Field(default_factory=lambda: new_id("grp"), primary_key=True)
    display_name: str = Field(index=True)
    external_id: Optional[str] = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ScimGroupMember(SQLModel, table=True):
    group_id: str = Field(foreign_key="scimgroup.id", primary_key=True)
    user_id: str = Field(foreign_key="user.id", primary_key=True)


# ----------------------------------------------------------------------------- coaching
class ReviewComment(SQLModel, table=True):
    """A coaching comment on a session, optionally pinned to one transcript turn. Learners can reply."""

    id: str = Field(default_factory=lambda: new_id("cmt"), primary_key=True)
    session_id: str = Field(index=True, foreign_key="roleplaysession.id")
    turn_id: Optional[int] = Field(default=None, foreign_key="turn.id")
    author_id: str = Field(foreign_key="user.id")
    kind: str = "comment"  # comment | praise | improve
    body: str
    created_at: datetime = Field(default_factory=utcnow)


class SessionReview(SQLModel, table=True):
    """A manager's sign-off on a session; may adjust the AI score (the AI score is kept)."""

    session_id: str = Field(primary_key=True, foreign_key="roleplaysession.id")
    reviewer_id: str = Field(foreign_key="user.id")
    ai_score: Optional[float] = None
    adjusted_score: Optional[float] = None
    reason: str = ""
    summary: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Notification(SQLModel, table=True):
    """In-app notification (bell)."""

    id: str = Field(default_factory=lambda: new_id("ntf"), primary_key=True)
    user_id: str = Field(index=True, foreign_key="user.id")
    kind: str  # review | comment | path_assigned | path_step | path_completed | call_ready
    title: str
    body: str = ""
    link: str = ""
    read: bool = Field(default=False, index=True)
    created_at: datetime = Field(default_factory=utcnow)


# ----------------------------------------------------------------------------- learning paths
class LearningPath(SQLModel, table=True):
    """An ordered sequence of scenarios; each step unlocks when the previous one is passed."""

    id: str = Field(default_factory=lambda: new_id("path"), primary_key=True)
    title: str
    description: str = ""
    team: Optional[str] = Field(default=None, index=True)  # None = everyone
    pass_mark: int = 70  # default per step
    is_published: bool = True
    created_by: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)


class PathStep(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("step"), primary_key=True)
    path_id: str = Field(index=True, foreign_key="learningpath.id")
    position: int
    scenario_id: str = Field(foreign_key="scenario.id")
    min_score: Optional[int] = None  # overrides the path pass mark


class PathEnrollment(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("path_id", "user_id", name="uq_enrollment_path_user"),)

    id: str = Field(default_factory=lambda: new_id("enr"), primary_key=True)
    path_id: str = Field(index=True, foreign_key="learningpath.id")
    user_id: str = Field(index=True, foreign_key="user.id")
    assigned_by: Optional[str] = None
    due_date: Optional[datetime] = None
    status: str = "IN_PROGRESS"  # IN_PROGRESS | COMPLETED
    steps_passed: int = 0
    started_at: datetime = Field(default_factory=utcnow)
    completed_at: Optional[datetime] = None


# ----------------------------------------------------------------------------- real-call analysis
class CallAnalysis(SQLModel, table=True):
    """A real conversation (uploaded recording or transcript) scored on the same rubric as roleplays."""

    id: str = Field(default_factory=lambda: new_id("call"), primary_key=True)
    user_id: str = Field(index=True, foreign_key="user.id")
    title: str
    source: str = "transcript"  # audio | transcript
    category: str = "sales"
    language: str = "en-IN"
    rubric_scenario_id: Optional[str] = Field(default=None, foreign_key="scenario.id")
    status: str = Field(default="PROCESSING", index=True)  # PROCESSING | READY | FAILED
    error: str = ""
    duration_seconds: Optional[int] = None
    turns_json: str = "[]"  # [{"speaker": "learner"|"persona", "text"}]
    evaluation_json: Optional[str] = None
    overall_score: Optional[float] = None
    practice_scenario_id: Optional[str] = Field(default=None, foreign_key="scenario.id")
    redacted: int = 0  # number of personal details masked
    legal_hold: bool = False
    transcript_purged_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utcnow)


# ----------------------------------------------------------------------------- persona library
class Persona(SQLModel, table=True):
    """A reusable customer type (angry, price-sensitive, sceptical CFO…) with an avatar and curveballs."""

    id: str = Field(default_factory=lambda: new_id("prs"), primary_key=True)
    name: str
    role: str
    archetype: str = ""  # short label, e.g. "Price-sensitive buyer"
    personality: str = ""
    background: str = ""
    hidden_goals: str = ""
    voice_speaker: str = "priya"
    voice_pace: float = 1.0
    appearance: str = ""  # used to generate the avatar
    curveballs_json: str = "[]"
    team: Optional[str] = None  # None = everyone
    avatar_status: str = "none"  # none | generating | ready | failed
    avatar_error: str = ""
    avatar_version: int = 0  # bumps on change (cache busting)
    created_by: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)

    @property
    def curveballs(self) -> list[str]:
        try:
            return [str(x) for x in json.loads(self.curveballs_json or "[]") if str(x).strip()]
        except json.JSONDecodeError:
            return []


class PersonaImage(SQLModel, table=True):
    """Avatar picture of a persona for one mood (stored in the database, ~60 KB WebP each)."""

    persona_id: str = Field(primary_key=True, foreign_key="persona.id")
    mood: str = Field(primary_key=True)
    content_type: str = "image/webp"
    data: bytes
    source: str = "generated"  # generated | uploaded
    created_at: datetime = Field(default_factory=utcnow)


class UserBadge(SQLModel, table=True):
    """A badge a learner has earned. Badges are kept even if a later review lowers the score that earned them."""
    user_id: str = Field(primary_key=True, foreign_key="user.id")
    badge: str = Field(primary_key=True)
    session_id: Optional[str] = None
    earned_at: datetime = Field(default_factory=utcnow)


class Challenge(SQLModel, table=True):
    """A time-boxed competition learners opt into, e.g. "most sessions this week" or "best objection-handling score"."""
    id: str = Field(default_factory=lambda: new_id("chl"), primary_key=True)
    title: str
    description: str = ""
    metric: str = "sessions"  # sessions | xp | best_score | avg_score
    target: Optional[float] = None  # optional finish line (e.g. 5 sessions, score 80)
    scenario_id: Optional[str] = None  # only sessions of this scenario count
    category: Optional[str] = None  # ...or of this category
    team: Optional[str] = Field(default=None, index=True)  # None = whole organisation
    starts_at: datetime
    ends_at: datetime
    created_by: str
    created_at: datetime = Field(default_factory=utcnow)


class ChallengeEntry(SQLModel, table=True):
    challenge_id: str = Field(primary_key=True, foreign_key="challenge.id")
    user_id: str = Field(primary_key=True, foreign_key="user.id")
    joined_at: datetime = Field(default_factory=utcnow)


# ----------------------------------------------------------------------------- data retention
class OrgSetting(SQLModel, table=True):
    """Organisation-wide settings stored as JSON (e.g. the retention policy)."""

    key: str = Field(primary_key=True)
    value_json: str = "{}"
    updated_by: Optional[str] = None
    updated_at: datetime = Field(default_factory=utcnow)

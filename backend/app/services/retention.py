"""Data retention (DPDP / GDPR): retention policy and scheduled purge, per-user export and erasure.

Audio is never stored: roleplay and call audio is transcribed in memory and discarded. What the platform keeps
about a person is transcripts, reports (which quote the learner), scores and account records; this module decides
how long each is kept.
"""
from __future__ import annotations

import io
import json
import logging
import secrets
import zipfile
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlmodel import Session, select

from .. import audit
from ..models import (Assignment, AuditEvent, CallAnalysis, Certificate, ChallengeEntry, Notification, OrgSetting,
                      PathEnrollment, ReviewComment, RoleplaySession, Role, Scenario, ScimGroupMember, SessionReview,
                      SsoTicket, Turn, User, UserBadge, UserIdentity, utcnow)

log = logging.getLogger(__name__)

POLICY_KEY = "retention_policy"
LAST_RUN_KEY = "retention_last_run"

DEFAULT_POLICY: dict[str, Any] = {
    "storage_mode": "full",       # full | scores_only (transcripts deleted as soon as a session is scored)
    "transcript_days": 0,         # roleplay transcripts + quotes in reports; 0 = keep
    "call_days": 0,               # real-call transcripts + quotes
    "session_delete_days": 0,     # delete whole sessions (scores too)
    "notification_days": 0,       # delete read notifications
    "audit_days": 0,              # audit trail; 0 = keep, otherwise at least 365
}
DAY_FIELDS = ("transcript_days", "call_days", "session_delete_days", "notification_days", "audit_days")
MIN_AUDIT_DAYS = 365
QUOTE_KEYS = {"evidence", "quote", "original"}  # learner/customer words quoted in reports


# ----------------------------------------------------------------------------- policy
def _setting(db: Session, key: str) -> dict[str, Any]:
    row = db.get(OrgSetting, key)
    try:
        return json.loads(row.value_json) if row else {}
    except json.JSONDecodeError:
        return {}


def _save_setting(db: Session, key: str, value: dict[str, Any], by: Optional[str] = None) -> None:
    row = db.get(OrgSetting, key) or OrgSetting(key=key)
    row.value_json, row.updated_by, row.updated_at = json.dumps(value), by, utcnow()
    db.add(row)


def get_policy(db: Session) -> dict[str, Any]:
    return {**DEFAULT_POLICY, **{k: v for k, v in _setting(db, POLICY_KEY).items() if k in DEFAULT_POLICY}}


def clean_policy(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate a policy; raises ValueError with a message fit for the user."""
    p = dict(DEFAULT_POLICY)
    mode = raw.get("storage_mode", "full")
    if mode not in ("full", "scores_only"):
        raise ValueError("storage_mode must be 'full' or 'scores_only'")
    p["storage_mode"] = mode
    for f in DAY_FIELDS:
        try:
            v = int(raw.get(f) or 0)
        except (TypeError, ValueError):
            raise ValueError(f"{f} must be a whole number of days")
        if v < 0 or v > 3650:
            raise ValueError(f"{f} must be between 0 and 3650 days")
        p[f] = v
    if 0 < p["audit_days"] < MIN_AUDIT_DAYS:
        raise ValueError(f"The audit trail must be kept for at least {MIN_AUDIT_DAYS} days (or forever)")
    if p["session_delete_days"] and p["transcript_days"] and p["session_delete_days"] < p["transcript_days"]:
        raise ValueError("Sessions cannot be deleted before their transcripts expire")
    return p


def set_policy(db: Session, raw: dict[str, Any], by: str) -> dict[str, Any]:
    p = clean_policy(raw)
    _save_setting(db, POLICY_KEY, p, by)
    db.commit()
    return p


def last_run(db: Session) -> Optional[dict[str, Any]]:
    return _setting(db, LAST_RUN_KEY) or None


# ----------------------------------------------------------------------------- transcript purge helpers
def scrub_quotes(obj: Any) -> Any:
    """Blank every quoted utterance in a report (criteria evidence, key moments, compliance quotes)."""
    if isinstance(obj, dict):
        return {k: ("" if k in QUOTE_KEYS and isinstance(v, str) else scrub_quotes(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub_quotes(x) for x in obj]
    return obj


def _scrub_json(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return raw
    try:
        return json.dumps(scrub_quotes(json.loads(raw)), ensure_ascii=False)
    except json.JSONDecodeError:
        return None


def purge_session_transcript(db: Session, rs: RoleplaySession) -> int:
    """Delete a session's turns and the quotes in its report; scores, metrics and coaching notes stay. Caller commits."""
    turns = db.exec(select(Turn).where(Turn.session_id == rs.id)).all()
    ids = [t.id for t in turns]
    if ids:
        for c in db.exec(select(ReviewComment).where(ReviewComment.turn_id.in_(ids))).all():
            c.turn_id = None  # comment stays, no longer pinned to the deleted line
            db.add(c)
        db.flush()
    for t in turns:
        db.delete(t)
    rs.evaluation_json = _scrub_json(rs.evaluation_json)
    rs.transcript_purged_at = utcnow()
    db.add(rs)
    return len(turns)


def purge_call_transcript(db: Session, c: CallAnalysis) -> None:
    c.turns_json = "[]"
    c.evaluation_json = _scrub_json(c.evaluation_json)
    c.transcript_purged_at = utcnow()
    db.add(c)


def delete_session_data(db: Session, rs: RoleplaySession) -> None:
    """Delete a session with its turns, review, comments and notifications. Certificates stay (unlinked). Caller commits."""
    for c in db.exec(select(ReviewComment).where(ReviewComment.session_id == rs.id)).all():
        db.delete(c)
    if (rv := db.get(SessionReview, rs.id)):
        db.delete(rv)
    for n in db.exec(select(Notification).where(Notification.link == f"/report/{rs.id}")).all():
        db.delete(n)
    db.flush()
    for t in db.exec(select(Turn).where(Turn.session_id == rs.id)).all():
        db.delete(t)
    for c in db.exec(select(Certificate).where(Certificate.session_id == rs.id)).all():
        c.session_id = None  # the achievement stays; the transcript behind it is erased
        db.add(c)
    for b in db.exec(select(UserBadge).where(UserBadge.session_id == rs.id)).all():
        b.session_id = None
        db.add(b)
    db.flush()
    db.delete(rs)


def after_scoring(db: Session, rs: RoleplaySession) -> bool:
    """Scores-only mode: drop the transcript as soon as the report exists. Caller commits."""
    if rs.legal_hold or get_policy(db)["storage_mode"] != "scores_only":
        return False
    u = db.get(User, rs.user_id)
    if u and u.legal_hold:
        return False
    purge_session_transcript(db, rs)
    return True


def after_call_analysis(db: Session, c: CallAnalysis) -> bool:
    if c.legal_hold or get_policy(db)["storage_mode"] != "scores_only":
        return False
    u = db.get(User, c.user_id)
    if u and u.legal_hold:
        return False
    purge_call_transcript(db, c)
    return True


# ----------------------------------------------------------------------------- scheduled purge
def _held_users(db: Session) -> set[str]:
    return set(db.exec(select(User.id).where(User.legal_hold == True)).all())  # noqa: E712


def _ended(rs: RoleplaySession) -> datetime:
    return rs.ended_at or rs.started_at


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=utcnow().tzinfo)  # SQLite returns naive UTC


def run_purge(db: Session, dry_run: bool = True, actor: Optional[str] = None, now: Optional[datetime] = None) -> dict[str, Any]:
    """Apply the policy. With dry_run, only count what would go (nothing is changed)."""
    now = now or utcnow()
    p = get_policy(db)
    held = _held_users(db)
    counts = {"session_transcripts": 0, "turns": 0, "call_transcripts": 0, "sessions_deleted": 0,
              "notifications": 0, "audit_events": 0, "skipped_legal_hold": 0}

    def cutoff(days: int) -> Optional[datetime]:
        return now - timedelta(days=days) if days else None

    # 1. whole sessions (before transcripts, so they are not counted twice)
    if (c := cutoff(p["session_delete_days"])):
        for rs in db.exec(select(RoleplaySession).where(RoleplaySession.started_at < c)).all():
            if _aware(_ended(rs)) >= c:
                continue
            if rs.legal_hold or rs.user_id in held:
                counts["skipped_legal_hold"] += 1
                continue
            counts["sessions_deleted"] += 1
            if not dry_run:
                delete_session_data(db, rs)
        if not dry_run:
            db.flush()

    # 2. transcripts (scores-only mode also sweeps anything older than a day that slipped through, e.g. abandoned)
    days = p["transcript_days"] or (1 if p["storage_mode"] == "scores_only" else 0)
    if (c := cutoff(days)):
        q = select(RoleplaySession).where(RoleplaySession.transcript_purged_at == None, RoleplaySession.started_at < c)  # noqa: E711
        for rs in db.exec(q).all():
            if _aware(_ended(rs)) >= c:
                continue
            if rs.legal_hold or rs.user_id in held:
                counts["skipped_legal_hold"] += 1
                continue
            n = db.exec(select(func.count()).select_from(Turn).where(Turn.session_id == rs.id)).one()
            counts["session_transcripts"] += 1
            counts["turns"] += n
            if not dry_run:
                purge_session_transcript(db, rs)

    # 3. real-call transcripts
    days = p["call_days"] or (1 if p["storage_mode"] == "scores_only" else 0)
    if (c := cutoff(days)):
        q = select(CallAnalysis).where(CallAnalysis.transcript_purged_at == None, CallAnalysis.created_at < c,  # noqa: E711
                                       CallAnalysis.status != "PROCESSING")
        for call in db.exec(q).all():
            if call.legal_hold or call.user_id in held:
                counts["skipped_legal_hold"] += 1
                continue
            counts["call_transcripts"] += 1
            if not dry_run:
                purge_call_transcript(db, call)

    # 4. read notifications
    if (c := cutoff(p["notification_days"])):
        rows = db.exec(select(Notification).where(Notification.read == True, Notification.created_at < c)).all()  # noqa: E712
        counts["notifications"] = len(rows)
        if not dry_run:
            for n in rows:
                db.delete(n)

    # 5. audit trail (purge events themselves are kept as long as anything else)
    if (c := cutoff(p["audit_days"])):
        rows = db.exec(select(AuditEvent).where(AuditEvent.created_at < c)).all()
        counts["audit_events"] = len(rows)
        if not dry_run:
            for e in rows:
                db.delete(e)

    result = {"dry_run": dry_run, "at": now.isoformat(), "policy": p, "counts": counts}
    if not dry_run:
        _save_setting(db, LAST_RUN_KEY, {"at": now.isoformat(), "counts": counts, "by": actor or "scheduler"})
        db.commit()
        result["audit_ref"] = audit.emit(db, "RETENTION_PURGE", actor=actor or "scheduler",
                                         detail=json.dumps(counts))
    return result


# ----------------------------------------------------------------------------- export
def _dt(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime) else v


def _row(obj: Any, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    d = obj.model_dump()
    out = {}
    for k, v in d.items():
        if k in drop or isinstance(v, bytes):
            continue
        if k.endswith("_json") and isinstance(v, str):
            try:
                out[k[:-5]] = json.loads(v)
                continue
            except json.JSONDecodeError:
                pass
        out[k] = _dt(v)
    return out


README = """Personal data export — {name} <{email}>
Exported {at} by {by}.

Files
  profile.json            your account (passwords are never exported: only a one-way hash is stored)
  sessions.json           practice sessions: transcript, report, scores, coaching notes and manager reviews
  calls.json              real calls you uploaded for analysis (transcript, report)
  certificates.json       certificates issued to you
  learning.json           assignments, learning-path enrolments, badges and challenges
  notifications.json      in-app notifications
  identities.json         single sign-on links (identity provider and subject id)
  audit.json              audit-trail events about you or performed by you

Recordings: audio is never stored. Voice is transcribed in memory and discarded.
Transcripts marked "transcript_purged_at" were deleted under the organisation's retention policy.
"""


def export_user(db: Session, u: User, by: User) -> bytes:
    """A ZIP of everything held about one person."""
    scen = {s.id: s.title for s in db.exec(select(Scenario)).all()}
    names = {x.id: x.name for x in db.exec(select(User)).all()}
    sessions = []
    for rs in db.exec(select(RoleplaySession).where(RoleplaySession.user_id == u.id).order_by(RoleplaySession.started_at)).all():
        d = _row(rs)
        d["scenario_title"] = scen.get(rs.scenario_id)
        d["transcript"] = [{"speaker": t.speaker, "text": t.text, "mood": t.mood, "at": _dt(t.created_at)}
                           for t in db.exec(select(Turn).where(Turn.session_id == rs.id).order_by(Turn.id)).all()]
        rv = db.get(SessionReview, rs.id)
        d["manager_review"] = ({**_row(rv), "reviewer": names.get(rv.reviewer_id)} if rv else None)
        d["comments"] = [{**_row(c), "author": names.get(c.author_id)}
                         for c in db.exec(select(ReviewComment).where(ReviewComment.session_id == rs.id)).all()]
        sessions.append(d)
    authored = [_row(c) for c in db.exec(select(ReviewComment).where(ReviewComment.author_id == u.id)).all()]
    files: dict[str, Any] = {
        "profile.json": _row(u, drop=("password_hash",)),
        "sessions.json": {"sessions": sessions, "comments_you_wrote": authored},
        "calls.json": [_row(c) for c in db.exec(select(CallAnalysis).where(CallAnalysis.user_id == u.id)).all()],
        "certificates.json": [{**_row(c), "scenario_title": scen.get(c.scenario_id)}
                              for c in db.exec(select(Certificate).where(Certificate.user_id == u.id)).all()],
        "learning.json": {
            "assignments": [{**_row(a), "scenario_title": scen.get(a.scenario_id)}
                            for a in db.exec(select(Assignment).where(Assignment.learner_id == u.id)).all()],
            "path_enrollments": [_row(e) for e in db.exec(select(PathEnrollment).where(PathEnrollment.user_id == u.id)).all()],
            "badges": [_row(b) for b in db.exec(select(UserBadge).where(UserBadge.user_id == u.id)).all()],
            "challenges": [_row(e) for e in db.exec(select(ChallengeEntry).where(ChallengeEntry.user_id == u.id)).all()],
        },
        "notifications.json": [_row(n) for n in db.exec(select(Notification).where(Notification.user_id == u.id)).all()],
        "identities.json": [_row(i) for i in db.exec(select(UserIdentity).where(UserIdentity.user_id == u.id)).all()],
        "audit.json": [_row(e) for e in db.exec(select(AuditEvent).where(or_(AuditEvent.actor == u.id, AuditEvent.target == u.id))
                                                .order_by(AuditEvent.created_at)).all()],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", README.format(name=u.name, email=u.email, at=utcnow().isoformat(timespec="seconds"),
                                               by="you" if by.id == u.id else f"{by.name} (administrator)"))
        for name, data in files.items():
            z.writestr(name, json.dumps(data, ensure_ascii=False, indent=2))
    return buf.getvalue()


# ----------------------------------------------------------------------------- erasure
class ErasureBlocked(Exception):
    pass


def erase_user(db: Session, u: User, by: User) -> dict[str, int]:
    """Delete a person's data and anonymise the account (kept so audit history and others' records stay consistent)."""
    if u.legal_hold:
        raise ErasureBlocked("This person is on legal hold. Lift the hold before erasing their data.")
    if u.id == by.id:
        raise ErasureBlocked("You cannot erase your own account.")
    if u.role == Role.ADMIN:
        admins = db.exec(select(func.count()).select_from(User).where(User.role == Role.ADMIN, User.active == True,  # noqa: E712
                                                                     User.deleted == False, User.id != u.id)).one()  # noqa: E712
        if not admins:
            raise ErasureBlocked("This is the last active administrator.")
    if db.exec(select(RoleplaySession.id).where(RoleplaySession.user_id == u.id, RoleplaySession.legal_hold == True)).first():  # noqa: E712
        raise ErasureBlocked("Some of this person's sessions are on legal hold.")
    if db.exec(select(CallAnalysis.id).where(CallAnalysis.user_id == u.id, CallAnalysis.legal_hold == True)).first():  # noqa: E712
        raise ErasureBlocked("Some of this person's calls are on legal hold.")

    counts = {"sessions": 0, "calls": 0, "certificates": 0, "other_records": 0}
    for rs in db.exec(select(RoleplaySession).where(RoleplaySession.user_id == u.id)).all():
        delete_session_data(db, rs)
        counts["sessions"] += 1
    db.flush()
    # private practice scenarios made from their calls (and anyone's sessions on them, which can only be theirs)
    private = db.exec(select(Scenario).where(Scenario.private_to == u.id)).all()
    for c in db.exec(select(CallAnalysis).where(CallAnalysis.user_id == u.id)).all():
        db.delete(c)
        counts["calls"] += 1
    for c in db.exec(select(Certificate).where(Certificate.user_id == u.id)).all():
        db.delete(c)
        counts["certificates"] += 1
    for model, col in ((Assignment, Assignment.learner_id), (PathEnrollment, PathEnrollment.user_id),
                       (UserBadge, UserBadge.user_id), (ChallengeEntry, ChallengeEntry.user_id),
                       (Notification, Notification.user_id), (UserIdentity, UserIdentity.user_id),
                       (SsoTicket, SsoTicket.user_id), (ScimGroupMember, ScimGroupMember.user_id)):
        for row in db.exec(select(model).where(col == u.id)).all():
            db.delete(row)
            counts["other_records"] += 1
    db.flush()
    for s in private:
        db.delete(s)
    # Audit events stay (accountability) but lose any copy of the name or e-mail.
    for e in db.exec(select(AuditEvent).where(or_(AuditEvent.actor == u.id, AuditEvent.target == u.id))).all():
        detail = e.detail
        for secret in {u.email, u.name}:
            if secret and len(secret) > 2:
                detail = detail.replace(secret, "[erased]")
        if detail != e.detail:
            e.detail = detail
            db.add(e)
    u.name, u.email = "Deleted user", f"erased-{u.id}@invalid"
    u.password_hash = "erased$" + secrets.token_hex(16)  # never verifies
    u.active, u.deleted, u.external_id, u.scim_managed = False, True, None, False
    u.leaderboard_opt_in, u.erased_at = False, utcnow()
    db.add(u)
    db.commit()
    return counts

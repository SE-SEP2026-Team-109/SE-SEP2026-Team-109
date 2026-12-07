"""C14 Account lifecycle (US-14: request account deletion; admin deactivate/blacklist).

Deletion (M1 US-14, M2 C14):
1. GET  /account/deletion-impact   shows the consequences first (pending requests, mentorships, sessions);
2. POST /account/deletion-request  with {"confirm": true} - without confirmation nothing happens;
   the account becomes "to_be_deleted" (sign-in is refused at once), pending requests close as withdrawn
   by System, active mentorships end (future sessions cancelled) and the other people are notified;
3. after the 30-day retention period the scheduler anonymises the personal data, but keeps the
   records needed for audit (requests, history, sessions, reports) with the person shown as "Deleted user".

Admin block (M2 C14, M1 edge case 3): deactivate or blacklist in ONE transaction - set the status,
close the user's pending requests as closed_by_admin (actor Admin), end every active mentorship and
notify the counterparts. Reactivation restores sign-in only.
"""

import secrets
from datetime import timedelta

from flask import current_app
from sqlalchemy import or_, select

from app import repositories as repo
from app.errors import BadRequest, Conflict, Forbidden, NotFound
from app.extensions import db
from app.models import (
    MentoringSession, Mentorship, MentorshipStatus, Request, RequestStatus, SessionStatus, User, UserRole, UserStatus, utcnow,
)
from app.security import hash_password
from app.services.mentoring_service import end_mentorship
from app.services.notification_service import notify
from app.services.request_service import move

RETENTION_DAYS = 30
ANON_DOMAIN = "anonymised.invalid"


def _pending_requests(user: User) -> list[Request]:
    return list(db.session.scalars(select(Request).where(Request.status == RequestStatus.pending,
                                                         or_(Request.sid == user.id, Request.mid == user.id))))


def _active_mentorships(user: User) -> list[Mentorship]:
    return list(db.session.scalars(select(Mentorship).join(Request, Request.id == Mentorship.rid).where(
        Mentorship.status == MentorshipStatus.active, or_(Request.sid == user.id, Request.mid == user.id))))


def impact(user: User) -> dict:
    mss = _active_mentorships(user)
    upcoming = 0
    if mss:
        upcoming = db.session.query(MentoringSession).filter(
            MentoringSession.mgid.in_([m.id for m in mss]), MentoringSession.start_time > utcnow(),
            MentoringSession.status.in_([SessionStatus.pending, SessionStatus.scheduled, SessionStatus.rescheduled])).count()
    return {
        "pending_requests": len(_pending_requests(user)),
        "active_mentorships": len(mss),
        "upcoming_sessions": upcoming,
        "retention_days": RETENTION_DAYS,
        "consequences": [
            "You are signed out and can no longer sign in.",
            "Your pending mentoring requests are closed and the other person is told.",
            "Your active mentorships end and upcoming sessions are cancelled.",
            f"After {RETENTION_DAYS} days your name, email, phone, photo and profile text are anonymised. "
            "Records needed for programme audit (requests, history, sessions, reports) are kept without your identity.",
        ],
    }


def request_deletion(user: User, confirm: bool) -> dict:
    if user.role == UserRole.admin:
        raise Forbidden("Administrator accounts cannot be deleted from here.")
    if not confirm:
        raise BadRequest("Please confirm the deletion by sending {\"confirm\": true}. Nothing was changed.")
    try:
        for req in _pending_requests(user):
            move(req, RequestStatus.withdrawn, None, "Closed because an account was deleted.")
            other = req.mid if req.sid == user.id else req.sid
            notify(other, "A pending mentoring request was closed because an account was deleted", "/notifications", req.id)
        for ms in _active_mentorships(user):
            end_mentorship(ms, "A mentorship ended because an account was deleted.")
        user.status = UserStatus.to_be_deleted
        user.delete_time = utcnow()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {"status": user.status.value, "delete_time": user.delete_time,
            "anonymise_after": user.delete_time + timedelta(days=RETENTION_DAYS)}


def set_status(admin: User, user_id: int, status: str, reason: str | None) -> User:
    target = repo.get_user(user_id)
    if target is None:
        raise NotFound("User not found.")
    if target.id == admin.id or target.role == UserRole.admin:
        raise Forbidden("Administrator accounts cannot be blocked here.")
    if target.status == UserStatus.to_be_deleted:
        raise Conflict("This account is scheduled for deletion and cannot be changed.")
    new = UserStatus(status)
    if new == target.status:
        raise Conflict(f"The account is already {new.value}.")
    try:
        if new in (UserStatus.deactive, UserStatus.blacklisted):
            for req in _pending_requests(target):
                move(req, RequestStatus.closed_by_admin, admin, reason or "Closed by an administrator.")
                other = req.mid if req.sid == target.id else req.sid
                notify(other, "A pending mentoring request was closed by an admin action", "/notifications", req.id)
            for ms in _active_mentorships(target):
                end_mentorship(ms, "A mentorship was ended by an administrator.")
            notify(target.id, "Your account has been " + ("deactivated" if new == UserStatus.deactive else "blocked")
                   + " by the programme admin.", None)
        else:
            notify(target.id, "Your account has been reactivated by the programme admin.", None)
        target.status = new
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return target


def anonymise(user: User) -> None:
    """Remove personal data but keep the rows other records point to (M1 US-14 AC 4-5)."""
    user.name = "Deleted user"
    user.email = f"deleted-{user.id}@{ANON_DOMAIN}"
    user.username = None
    user.phone = None
    user.photo = None
    user.password = hash_password(secrets.token_urlsafe(24))  # nobody can sign in
    if user.student:
        user.student.rollno = None
        user.student.mneeds = None
        user.student.careergoal = None
        user.student.skills = []
    if user.mentor:
        user.mentor.bio = None
        user.mentor.linkedin = None
    for req in db.session.scalars(select(Request).where(Request.sid == user.id)):
        req.student_message = "[removed]"
    user.user_tags.clear()


def purge_due() -> int:
    """C16 job: anonymise accounts whose deletion was requested more than 30 days ago."""
    cutoff = utcnow() - timedelta(days=RETENTION_DAYS)
    due = [u for u in db.session.scalars(select(User).where(User.status == UserStatus.to_be_deleted, User.delete_time <= cutoff))
           if not u.email.endswith("@" + ANON_DOMAIN)]
    for u in due:
        anonymise(u)
    if due:
        db.session.commit()
    return len(due)

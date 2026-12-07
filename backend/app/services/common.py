"""Shared helpers for the Sprint 2 services (M2 shared mechanism "Participant guard").

A record that belongs to a mentorship can only be seen or changed by the two people in
that mentorship. Everyone else gets 404 (not 403), so ids cannot be probed (M1 section 4.2).
"""

from app.errors import NotFound
from app.extensions import db
from app.models import Mentorship, MentorshipStatus, User, UserRole


def participant_mentorship(user: User, mentoring_id: int) -> Mentorship:
    ms = db.session.get(Mentorship, mentoring_id)
    if ms is None or user.id not in (ms.request.sid, ms.request.mid):
        raise NotFound("Mentoring relationship not found.")
    return ms


def other_party(ms: Mentorship, user_id: int) -> int:
    return ms.request.mid if user_id == ms.request.sid else ms.request.sid


def role_in(ms: Mentorship, user_id: int) -> str:
    return "student" if user_id == ms.request.sid else "mentor"


def is_active(ms: Mentorship) -> bool:
    return ms.status == MentorshipStatus.active


def require_role(user: User, *roles: UserRole, message: str) -> None:
    from app.errors import Forbidden
    if user.role not in roles:
        raise Forbidden(message)

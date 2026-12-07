"""C11 Feedback (US-12) and anonymous platform feedback.

Rules (M2 C11 and Meeting 4/8 decisions):
* session feedback: one per completed session per participant; three criteria rated 1-5
  (communication, helpfulness, preparedness) plus comments up to 500 characters;
* final feedback: one per mentorship per participant; only a student's final feedback may be
  made public (shown on the mentor's profile, without the student's name);
* feedback can be edited by its author for 15 minutes after it was given;
* the person who receives feedback sees it without the giver's identity;
* admins and coordinators read session feedback anonymised (scores and comments only);
* platform feedback is anonymous: no user id is stored at all.
"""

from datetime import timedelta

from sqlalchemy import select

from app import repositories as repo
from app.errors import BadRequest, Conflict, Forbidden, NotFound
from app.extensions import db
from app.models import (
    Feedback, FeedbackKind, MentoringSession, PlatformFeedback, SessionStatus, User, UserRole, VerificationStatus, utcnow,
)
from app.schemas import FeedbackEdit, FeedbackScores, FinalFeedbackIn, PlatformFeedbackIn
from app.services.common import other_party, participant_mentorship, role_in
from app.services.notification_service import notify, notify_role
from app.services.session_service import get_for as get_session_for, mentorship_of

EDIT_WINDOW = timedelta(minutes=15)


def _scores(f: Feedback, data: FeedbackScores) -> None:
    f.communication_rating, f.helpfulness_rating, f.preparedness_rating = data.communication, data.helpfulness, data.preparedness
    f.rating = round((data.communication + data.helpfulness + data.preparedness) / 3)
    f.comments = data.comments


def give_session(user: User, session_id: int, data: FeedbackScores) -> Feedback:
    s: MentoringSession = get_session_for(user, session_id)  # 404 for non-participants
    if s.status != SessionStatus.completed:
        raise Conflict("Feedback can only be given for a completed session.")
    if db.session.scalar(select(Feedback.id).where(Feedback.session_id == s.id, Feedback.giver_id == user.id)):
        raise Conflict("You already gave feedback for this session.")
    ms = mentorship_of(s)
    f = Feedback(mgid=ms.id, session_id=s.id, giver_id=user.id, receiver_id=other_party(ms, user.id), kind=FeedbackKind.session)
    _scores(f, data)
    db.session.add(f)
    db.session.commit()
    return f


def give_final(user: User, mentoring_id: int, data: FinalFeedbackIn) -> Feedback:
    ms = participant_mentorship(user, mentoring_id)
    if db.session.scalar(select(Feedback.id).where(Feedback.mgid == ms.id, Feedback.giver_id == user.id,
                                                   Feedback.kind == FeedbackKind.final)):
        raise Conflict("You already gave final feedback for this mentorship.")
    if data.is_public and role_in(ms, user.id) != "student":
        raise BadRequest("Only a student's final feedback can be made public.")
    f = Feedback(mgid=ms.id, session_id=None, giver_id=user.id, receiver_id=other_party(ms, user.id),
                 kind=FeedbackKind.final, is_public=bool(data.is_public))
    _scores(f, data)
    db.session.add(f)
    db.session.commit()
    return f


def edit(user: User, feedback_id: int, data: FeedbackEdit) -> Feedback:
    f = db.session.get(Feedback, feedback_id)
    if f is None or f.giver_id != user.id:
        raise NotFound("Feedback not found.")
    if utcnow() - f.created_on > EDIT_WINDOW:
        raise Conflict("The 15-minute edit window has closed.")
    _scores(f, data)
    if data.is_public is not None:
        if data.is_public and (f.kind != FeedbackKind.final or user.role != UserRole.student):
            raise BadRequest("Only a student's final feedback can be made public.")
        f.is_public = data.is_public
    db.session.commit()
    return f


def mine(user: User) -> dict:
    given = list(db.session.scalars(select(Feedback).where(Feedback.giver_id == user.id).order_by(Feedback.created_on.desc())))
    received = list(db.session.scalars(select(Feedback).where(Feedback.receiver_id == user.id).order_by(Feedback.created_on.desc())))
    return {"given": given, "received": received}


def public_for_mentor(mentor_id: int) -> list[Feedback]:
    mentor = repo.get_user(mentor_id)
    if mentor is None or mentor.role != UserRole.mentor or mentor.mentor.veri_status != VerificationStatus.verified:
        raise NotFound("Mentor not found.")
    return list(db.session.scalars(select(Feedback).where(Feedback.receiver_id == mentor_id, Feedback.is_public.is_(True),
                                                          Feedback.kind == FeedbackKind.final).order_by(Feedback.created_on.desc())))


def all_for_staff(viewer: User) -> list[Feedback]:
    if viewer.role not in (UserRole.admin, UserRole.coordinator):
        raise Forbidden("Only admins and coordinators can read all feedback.")
    return list(db.session.scalars(select(Feedback).order_by(Feedback.created_on.desc())))


def platform_create(data: PlatformFeedbackIn) -> PlatformFeedback:
    pf = PlatformFeedback(category=data.category, rating=data.rating, comments=data.comments)  # no user id: anonymous
    db.session.add(pf)
    notify_role(UserRole.admin, "New anonymous platform feedback received", "/admin/dashboard?tab=content")
    db.session.commit()
    return pf


def platform_list() -> list[PlatformFeedback]:
    return list(db.session.scalars(select(PlatformFeedback).order_by(PlatformFeedback.created_on.desc())))

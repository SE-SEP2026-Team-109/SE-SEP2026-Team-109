"""C8 Availability (US-16: manage mentor availability).

Rules (M1 US-16, M2 C8):
* mentors add, update and remove their own time slots;
* past slots cannot be offered, and a mentor's slots may not overlap (409);
* a slot held by a pending or scheduled session cannot be changed or removed (409) - cancel or
  reschedule the session first (M2: "a booked slot cannot be removed without cancelling its session");
* students see a mentor's free future slots only while they have an active mentorship with that mentor.
"""

from sqlalchemy import select

from app import repositories as repo
from app.errors import Conflict, Forbidden, NotFound
from app.extensions import db
from app.models import Availability, MentorAvailabilityStatus, MentoringSession, SessionStatus, User, UserRole, utcnow
from app.schemas import SlotIn

HOLDING = (SessionStatus.pending, SessionStatus.scheduled, SessionStatus.rescheduled)


def holding_session(slot: Availability) -> MentoringSession | None:
    return db.session.scalar(select(MentoringSession).where(MentoringSession.available_id == slot.id,
                                                            MentoringSession.status.in_(HOLDING)))


def _require_mentor(user: User) -> None:
    if user.role != UserRole.mentor:
        raise Forbidden("Only mentors manage availability slots.")


def _check(mentor_id: int, data: SlotIn, exclude_id: int | None = None) -> None:
    if data.start_time <= utcnow():
        raise Conflict("Past time slots cannot be offered.")
    stmt = select(Availability).where(Availability.mid == mentor_id, Availability.start_time < data.end_time,
                                      Availability.end_time > data.start_time,
                                      Availability.status != MentorAvailabilityStatus.unavailable)
    if exclude_id is not None:
        stmt = stmt.where(Availability.id != exclude_id)
    if db.session.scalar(stmt.limit(1)) is not None:
        raise Conflict("This slot overlaps one of your existing slots.")


def _own_slot(user: User, slot_id: int) -> Availability:
    _require_mentor(user)
    slot = db.session.get(Availability, slot_id)
    if slot is None or slot.mid != user.id or slot.status == MentorAvailabilityStatus.unavailable:
        raise NotFound("Slot not found.")
    return slot


def list_own(user: User) -> list[Availability]:
    _require_mentor(user)
    return list(db.session.scalars(select(Availability).where(
        Availability.mid == user.id, Availability.status != MentorAvailabilityStatus.unavailable).order_by(Availability.start_time)))


def create(user: User, data: SlotIn) -> Availability:
    _require_mentor(user)
    _check(user.id, data)
    slot = Availability(mid=user.id, start_time=data.start_time, end_time=data.end_time, date=data.start_time.date(),
                        status=MentorAvailabilityStatus.available)
    db.session.add(slot)
    db.session.commit()
    return slot


def update(user: User, slot_id: int, data: SlotIn) -> Availability:
    slot = _own_slot(user, slot_id)
    if holding_session(slot):
        raise Conflict("This slot has a pending or scheduled session. Cancel or reschedule the session first.")
    _check(user.id, data, exclude_id=slot.id)
    slot.start_time, slot.end_time, slot.date = data.start_time, data.end_time, data.start_time.date()
    db.session.commit()
    return slot


def remove(user: User, slot_id: int) -> None:
    slot = _own_slot(user, slot_id)
    if holding_session(slot):
        raise Conflict("This slot has a pending or scheduled session. Cancel or reschedule the session first.")
    # Soft remove: keeps the row if a past (completed/cancelled) session still points at it.
    slot.status = MentorAvailabilityStatus.unavailable
    db.session.commit()


def for_mentee(viewer: User, mentor_id: int) -> list[Availability]:
    """GET /mentors/{id}/availability - free future slots, only for that mentor's current mentees."""
    mentor = repo.get_user(mentor_id)
    if mentor is None or mentor.role != UserRole.mentor:
        raise NotFound("Mentor not found.")
    if viewer.role != UserRole.student or repo.active_mentorship_between(viewer.id, mentor_id) is None:
        raise Forbidden("Availability is shown only to students with an active mentorship with this mentor.")
    return list(db.session.scalars(select(Availability).where(
        Availability.mid == mentor_id, Availability.status == MentorAvailabilityStatus.available,
        Availability.start_time > utcnow()).order_by(Availability.start_time)))

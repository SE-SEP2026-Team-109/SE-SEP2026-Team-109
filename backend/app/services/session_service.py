"""C9 Sessions and C10 Action items (US-12: session feedback and action items).

Session lifecycle (M2 C9, key flow 5.5):
  student books a free slot of their own mentor        -> pending   (slot held, mentor notified)
  mentor confirms / declines                            -> scheduled / declined (slot freed on decline)
  either participant cancels a future session          -> cancelled (slot freed, other side notified)
  either participant moves it to another free slot     -> pending (by student) / scheduled (by mentor)
  notes written after the start time                   -> completed
  scheduler: scheduled sessions past their end time    -> completed
A past session can also be logged directly (US-12 "log date, duration, summary"); its date cannot be
in the future. The slot's UNIQUE link (session.available_id) is the final guard against double booking,
and a freed slot is unlinked so it can be booked again.

Action items (M2 C10): only on completed sessions; assigned to the student or the mentor of that
mentorship; only the assignee changes the status; only the creator deletes.
"""

from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app import repositories as repo
from app.errors import BadRequest, Conflict, Forbidden, NotFound
from app.extensions import db
from app.models import (
    Availability, MentorAvailabilityStatus, MentoringSession, Mentorship, Request, SessionActionItem, SessionStatus,
    User, UserRole, utcnow,
)
from app.services.common import is_active, other_party, participant_mentorship, role_in
from app.services.notification_service import notify

UPCOMING = (SessionStatus.pending, SessionStatus.scheduled, SessionStatus.rescheduled)


def fmt(dt) -> str:
    return dt.strftime("%d %b %Y %H:%M UTC")


def link_for(user_id: int, ms: Mentorship) -> str:
    return "/student/sessions" if user_id == ms.request.sid else "/mentor/sessions"


def _session_for(user: User, session_id: int) -> MentoringSession:
    s = db.session.get(MentoringSession, session_id)
    if s is None:
        raise NotFound("Session not found.")
    ms = db.session.get(Mentorship, s.mgid)
    if user.id not in (ms.request.sid, ms.request.mid):
        raise NotFound("Session not found.")
    return s


def mentorship_of(s: MentoringSession) -> Mentorship:
    return db.session.get(Mentorship, s.mgid)


def _free_slot(s: MentoringSession) -> None:
    if s.available_id:
        slot = db.session.get(Availability, s.available_id)
        if slot is not None and slot.status == MentorAvailabilityStatus.in_a_session:
            slot.status = MentorAvailabilityStatus.available
        s.available_id = None  # unlink so the slot can be booked again (UNIQUE constraint)


def _bookable_slot(slot_id: int, mentor_id: int) -> Availability:
    slot = db.session.get(Availability, slot_id)
    if slot is None or slot.status == MentorAvailabilityStatus.unavailable:
        raise NotFound("Slot not found.")
    if slot.mid != mentor_id:
        raise Forbidden("You can only book slots offered by your own mentor.")
    if slot.status != MentorAvailabilityStatus.available:
        raise Conflict("This slot has just been taken. Choose another one.")
    if slot.start_time <= utcnow():
        raise Conflict("This slot is in the past.")
    return slot


def _commit_booking():
    try:
        db.session.commit()
    except IntegrityError:  # UNIQUE(session.available_id): somebody booked the same slot at the same moment
        db.session.rollback()
        raise Conflict("This slot has just been taken. Choose another one.")


# ---------------- reading ----------------

def list_for(user: User, status: str | None = None) -> list[MentoringSession]:
    stmt = (select(MentoringSession).join(Mentorship, Mentorship.id == MentoringSession.mgid)
            .join(Request, Request.id == Mentorship.rid).where(or_(Request.sid == user.id, Request.mid == user.id)))
    if status:
        try:
            stmt = stmt.where(MentoringSession.status == SessionStatus(status))
        except ValueError:
            raise BadRequest("Unknown session status.")
    return list(db.session.scalars(stmt.order_by(MentoringSession.start_time.desc(), MentoringSession.id.desc())))


def get_for(user: User, session_id: int) -> MentoringSession:
    return _session_for(user, session_id)


# ---------------- C9 lifecycle ----------------

def book(user: User, slot_id: int) -> MentoringSession:
    if user.role != UserRole.student:
        raise Forbidden("Only students book sessions.")
    ms = repo.active_mentorship_for_student(user.id)
    if ms is None:
        raise Conflict("You need an active mentorship before booking a session.")
    slot = _bookable_slot(slot_id, ms.request.mid)
    s = MentoringSession(mgid=ms.id, available_id=slot.id, start_time=slot.start_time, end_time=slot.end_time,
                         status=SessionStatus.pending)
    slot.status = MentorAvailabilityStatus.in_a_session
    db.session.add(s)
    db.session.flush()
    notify(ms.request.mid, f"{user.name} requested a session for {fmt(slot.start_time)}", "/mentor/sessions")
    _commit_booking()
    return s


def respond(user: User, session_id: int, accept: bool, reason: str | None = None) -> MentoringSession:
    s = _session_for(user, session_id)
    ms = mentorship_of(s)
    if user.id != ms.request.mid:
        raise Forbidden("Only the mentor can confirm or decline a session request.")
    if s.status != SessionStatus.pending:
        raise Conflict("Only pending session requests can be confirmed or declined.")
    if accept:
        s.status = SessionStatus.scheduled
        notify(ms.request.sid, f"Your session on {fmt(s.start_time)} is confirmed", "/student/sessions")
    else:
        s.status = SessionStatus.declined
        s.mentor_response = reason
        _free_slot(s)
        notify(ms.request.sid, f"Your session request for {fmt(s.start_time)} was declined", "/student/sessions")
    db.session.commit()
    return s


def cancel(user: User, session_id: int) -> MentoringSession:
    s = _session_for(user, session_id)
    ms = mentorship_of(s)
    if s.status not in UPCOMING:
        raise Conflict("Only upcoming sessions can be cancelled.")
    if s.start_time <= utcnow():
        raise Conflict("This session has already started.")
    s.status = SessionStatus.cancelled
    _free_slot(s)
    other = other_party(ms, user.id)
    notify(other, f"{user.name} cancelled the session on {fmt(s.start_time)}", link_for(other, ms))  # US-16 AC 5
    db.session.commit()
    return s


def reschedule(user: User, session_id: int, slot_id: int) -> MentoringSession:
    s = _session_for(user, session_id)
    ms = mentorship_of(s)
    if not is_active(ms):
        raise Conflict("This mentorship has ended.")
    if s.status not in UPCOMING:
        raise Conflict("Only upcoming sessions can be rescheduled.")
    if s.start_time <= utcnow():
        raise Conflict("This session has already started.")
    if s.available_id == slot_id:
        raise BadRequest("Choose a different slot.")
    new = _bookable_slot(slot_id, ms.request.mid)
    was = s.start_time
    _free_slot(s)
    db.session.flush()
    by_student = user.id == ms.request.sid
    s.available_id, s.start_time, s.end_time = new.id, new.start_time, new.end_time
    s.status = SessionStatus.pending if by_student else SessionStatus.scheduled
    new.status = MentorAvailabilityStatus.in_a_session
    other = other_party(ms, user.id)
    notify(other, f"{user.name} moved the session from {fmt(was)} to {fmt(new.start_time)}"
                  + (". Please confirm it." if by_student else ""), link_for(other, ms))
    _commit_booking()
    return s


def add_notes(user: User, session_id: int, notes: str) -> MentoringSession:
    s = _session_for(user, session_id)
    if not is_active(mentorship_of(s)):
        raise Conflict("This mentorship has ended; its sessions are read-only history.")
    if s.status in (SessionStatus.cancelled, SessionStatus.declined, SessionStatus.pending):
        raise Conflict("Notes can only be added to a scheduled or completed session.")
    if s.start_time > utcnow():
        raise Conflict("Session notes cannot be added before the session starts.")
    s.notes = notes
    s.status = SessionStatus.completed
    db.session.commit()
    return s


def log_past(user: User, mentoring_id: int, start_time, duration_minutes: int, notes: str) -> MentoringSession:
    ms = participant_mentorship(user, mentoring_id)
    if not is_active(ms):
        raise Conflict("This mentorship has ended; its sessions are read-only history.")
    if start_time > utcnow():
        raise BadRequest("Session dates cannot be in the future.")  # US-12 AC 3
    s = MentoringSession(mgid=ms.id, available_id=None, start_time=start_time,
                         end_time=start_time + timedelta(minutes=duration_minutes), status=SessionStatus.completed, notes=notes)
    db.session.add(s)
    db.session.commit()
    return s


def complete_due() -> int:
    """C16 job: scheduled sessions whose end time has passed become completed."""
    due = list(db.session.scalars(select(MentoringSession).where(
        MentoringSession.status.in_([SessionStatus.scheduled, SessionStatus.rescheduled]),
        MentoringSession.end_time < utcnow())))
    for s in due:
        s.status = SessionStatus.completed
    if due:
        db.session.commit()
    return len(due)


# ---------------- C10 action items ----------------

def list_items(user: User, session_id: int) -> list[SessionActionItem]:
    s = _session_for(user, session_id)
    return list(db.session.scalars(select(SessionActionItem).where(SessionActionItem.session_id == s.id).order_by(SessionActionItem.id)))


def add_item(user: User, session_id: int, item: str, assigned_to: str, description: str | None) -> SessionActionItem:
    s = _session_for(user, session_id)
    ms = mentorship_of(s)
    if not is_active(ms):
        raise Conflict("This mentorship has ended; its action items are read-only history.")
    if s.status != SessionStatus.completed:
        raise Conflict("Action items can be added once the session is completed.")
    assignee = ms.request.sid if assigned_to == "student" else ms.request.mid  # always one of the two participants
    it = SessionActionItem(session_id=s.id, item=item, description=description, assigned_to=assignee, created_by=user.id, status=False)
    db.session.add(it)
    if assignee != user.id:
        notify(assignee, f"New action item from {user.name}: {item[:80]}", link_for(assignee, ms))
    db.session.commit()
    return it


def _item_for(user: User, item_id: int) -> tuple[SessionActionItem, MentoringSession]:
    it = db.session.get(SessionActionItem, item_id)
    if it is None:
        raise NotFound("Action item not found.")
    s = _session_for(user, it.session_id)  # 404 for people outside the mentorship
    return it, s


def set_item_status(user: User, item_id: int, done: bool) -> SessionActionItem:
    it, s = _item_for(user, item_id)
    if not is_active(mentorship_of(s)):
        raise Conflict("This mentorship has ended; its action items are read-only history.")
    if it.assigned_to != user.id:
        raise Forbidden("Only the person this action item is assigned to can change its status.")
    it.status = done
    db.session.commit()
    return it


def delete_item(user: User, item_id: int) -> None:
    it, s = _item_for(user, item_id)
    if not is_active(mentorship_of(s)):
        raise Conflict("This mentorship has ended; its action items are read-only history.")
    if it.created_by != user.id:
        raise Forbidden("Only the person who created this action item can delete it.")
    db.session.delete(it)
    db.session.commit()


def my_items(user: User) -> list[SessionActionItem]:
    ids = [s.id for s in list_for(user)]
    if not ids:
        return []
    return list(db.session.scalars(select(SessionActionItem).where(SessionActionItem.session_id.in_(ids)).order_by(SessionActionItem.id)))


def role_label(ms: Mentorship, user_id: int | None) -> str | None:
    return role_in(ms, user_id) if user_id else None

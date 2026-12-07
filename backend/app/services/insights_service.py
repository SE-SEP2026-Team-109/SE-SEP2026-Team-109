"""C15 Insights and matching (US-11: monitor platform participation; coordinator matching).

Privacy rules (M1 US-11, M2 C15, M2 Meeting 5):
* /insights/stats is for administrators only (US-11 AC: "strictly accessible only to Administrator roles");
* every insight is an aggregate - no names, emails or request message content;
* stuck requests are shown by id, status and age only;
* unmatched students are shown without name or email (anonymous until matched);
* assigning a mentor is done through POST /api/requests (C5), so capacity and the mentor's
  acceptance are still required.
"""

from datetime import timedelta

from sqlalchemy import func, select

from app import repositories as repo
from app.errors import Conflict, NotFound
from app.extensions import db
from app.models import (
    Feedback, MentoringSession, Mentor, Mentorship, MentorshipStatus, ReportStatus, ReportUser, Request, RequestStatus,
    SessionStatus, TrackGoal, TrackGoalStatus, User, UserRole, UserStatus, VerificationStatus, utcnow,
)

STUCK_AFTER_DAYS = 7


def _count(stmt) -> int:
    return db.session.scalar(stmt) or 0


def stats() -> dict:
    by_status = dict(db.session.execute(select(Request.status, func.count(Request.id)).group_by(Request.status)).all())
    req = {s.value: by_status.get(s, 0) for s in RequestStatus}
    decided = req["accepted"] + req["rejected"]
    active_users = select(func.count(User.id)).where(User.status == UserStatus.active)
    verified = select(func.count(User.id)).join(Mentor, Mentor.id == User.id).where(
        User.status == UserStatus.active, Mentor.veri_status == VerificationStatus.verified)
    counts = repo.active_mentorship_counts()
    mentors = list(db.session.scalars(select(Mentor).join(User, User.id == Mentor.id).where(
        User.status == UserStatus.active, Mentor.veri_status == VerificationStatus.verified)))
    avg = db.session.scalar(select(func.avg(Feedback.rating)))
    return {
        "users": {
            "students": _count(active_users.where(User.role == UserRole.student)),
            "mentors_verified": _count(verified),
            "mentors_awaiting_verification": _count(select(func.count(Mentor.id)).where(Mentor.veri_status == VerificationStatus.pending)),
            "coordinators": _count(active_users.where(User.role == UserRole.coordinator)),
            "deactivated_or_blocked": _count(select(func.count(User.id)).where(User.status.in_([UserStatus.deactive, UserStatus.blacklisted]))),
            "scheduled_for_deletion": _count(select(func.count(User.id)).where(User.status == UserStatus.to_be_deleted)),
        },
        "requests": {**req, "total": sum(req.values()),
                     "acceptance_rate": round(req["accepted"] / decided * 100, 1) if decided else None},
        "mentorships": {
            "active": _count(select(func.count(Mentorship.id)).where(Mentorship.status == MentorshipStatus.active)),
            "ended": _count(select(func.count(Mentorship.id)).where(Mentorship.status == MentorshipStatus.inactive)),
        },
        "capacity": {
            "mentors_with_free_places": sum(1 for m in mentors if not m.pause and m.capacity - counts.get(m.id, 0) > 0),
            "free_places": sum(0 if m.pause else max(0, m.capacity - counts.get(m.id, 0)) for m in mentors),
        },
        "sessions": {s.value: _count(select(func.count(MentoringSession.id)).where(MentoringSession.status == s))
                     for s in (SessionStatus.pending, SessionStatus.scheduled, SessionStatus.completed, SessionStatus.cancelled)},
        "goals": {s.value: _count(select(func.count(TrackGoal.id)).where(TrackGoal.status == s))
                  for s in (TrackGoalStatus.todo, TrackGoalStatus.in_progress, TrackGoalStatus.done)},
        "feedback": {"count": _count(select(func.count(Feedback.id))), "average_rating": round(float(avg), 2) if avg else None},
        "reports": {s.value: _count(select(func.count(ReportUser.id)).where(ReportUser.status == s)) for s in ReportStatus},
        "generated_at": utcnow(),
    }


def supply_demand() -> list[dict]:
    """Per interest area: how many unmatched students want it vs free mentor places offering it."""
    counts = repo.active_mentorship_counts()
    students = [u for u in db.session.scalars(select(User).where(User.role == UserRole.student, User.status == UserStatus.active))
                if repo.active_mentorship_for_student(u.id) is None]
    mentors = list(db.session.scalars(select(User).join(Mentor, Mentor.id == User.id).where(
        User.status == UserStatus.active, Mentor.veri_status == VerificationStatus.verified)))
    areas = sorted({ut.tag.name for s in students for ut in s.user_tags if ut.tag and ut.tag.t_status})
    rows = []
    for area in areas:
        demand = sum(1 for s in students if any(ut.tag and ut.tag.name == area for ut in s.user_tags))
        offering = [m for m in mentors if any(ut.tag and ut.tag.name == area for ut in m.user_tags)
                    or (m.mentor.career_area or "").lower() == area.lower()]
        supply = sum(0 if m.mentor.pause else max(0, m.mentor.capacity - counts.get(m.id, 0)) for m in offering)
        rows.append({"area": area, "demand": demand, "free_places": supply, "gap": demand - supply})
    return sorted(rows, key=lambda r: (-r["gap"], r["area"]))


def stuck_requests() -> list[dict]:
    now = utcnow()
    rows = db.session.scalars(select(Request).where(Request.status == RequestStatus.pending,
                                                    Request.created_on <= now - timedelta(days=STUCK_AFTER_DAYS)).order_by(Request.created_on))
    return [{"id": r.id, "status": r.status.value, "age_days": (now - r.created_on).days,
             "days_left": max(0, (r.expires_on - now).days), "reminded": r.reminded_on is not None} for r in rows]


def unmatched_students() -> list[User]:
    return [u for u in db.session.scalars(select(User).where(User.role == UserRole.student, User.status == UserStatus.active).order_by(User.id))
            if repo.active_mentorship_for_student(u.id) is None]


def candidates(student_id: int) -> tuple[User, list[tuple[User, int, list[str]]]]:
    student = repo.get_user(student_id)
    if student is None or student.role != UserRole.student:
        raise NotFound("Student not found.")
    if repo.active_mentorship_for_student(student_id):
        raise Conflict("This student already has a mentor.")
    wanted = {ut.tag.name for ut in student.user_tags if ut.tag}
    counts = repo.active_mentorship_counts()
    out = []
    for m in db.session.scalars(select(User).join(Mentor, Mentor.id == User.id).where(
            User.status == UserStatus.active, Mentor.veri_status == VerificationStatus.verified, Mentor.pause.is_(False))):
        if m.mentor.capacity - counts.get(m.id, 0) <= 0:
            continue
        shared = sorted(wanted & {ut.tag.name for ut in m.user_tags if ut.tag})
        out.append((m, len(shared), shared))
    out.sort(key=lambda t: (-t[1], -(t[0].mentor.capacity - counts.get(t[0].id, 0)), t[0].name or ""))
    return student, out

"""C7 Goals (US-10: define and track career goals).

Rules (M1 US-10, M2 C7, M2 Meeting 5/7 decisions):
* only the student who owns a goal can create, edit, change status or delete it;
* the target date cannot be in the past;
* visibility: private (only me), mentors / public (any mentor, shown anonymously),
  mentorship_only (only my current mentor; needs an active mentorship);
* mentors read goals but never edit them; coordinators and admins can read every non-private goal;
* a goal created during a mentorship is linked to it and becomes read-only history when that
  mentorship ends (M2 C6 "after ending: sessions, action items and goals become read-only");
* deleting is a soft delete (status "delete") so the history is kept.
"""

from datetime import date, datetime

from sqlalchemy import select

from app import repositories as repo
from app.errors import BadRequest, Conflict, Forbidden, NotFound
from app.extensions import db
from app.models import GoalVisibility, Mentorship, MentorshipStatus, Request, TrackGoal, TrackGoalStatus, User, UserRole
from app.schemas import GoalCreate, GoalUpdate

OPEN_TO_MENTORS = (GoalVisibility.mentors, GoalVisibility.public)


def _check_deadline(deadline: date) -> datetime:
    if deadline < date.today():
        raise BadRequest("The target date cannot be in the past.")
    return datetime(deadline.year, deadline.month, deadline.day)


def _clean_tags(tags: list[str]) -> list[str]:
    return list(dict.fromkeys(t.strip()[:40] for t in tags if t and t.strip()))


def _require_student(user: User) -> None:
    if user.role != UserRole.student:
        raise Forbidden("Only students have career goals.")


def _own_goal(user: User, goal_id: int) -> TrackGoal:
    _require_student(user)
    goal = db.session.get(TrackGoal, goal_id)
    if goal is None or goal.sid != user.id or goal.status == TrackGoalStatus.delete:
        raise NotFound("Goal not found.")
    if goal.mgid is not None:
        ms = db.session.get(Mentorship, goal.mgid)
        if ms is None or ms.status != MentorshipStatus.active:
            raise Conflict("This goal belongs to an ended mentorship and is now read-only history.")
    return goal


def _visibility_allowed(student_id: int, visibility: GoalVisibility) -> None:
    if visibility == GoalVisibility.mentorship_only and repo.active_mentorship_for_student(student_id) is None:
        raise Conflict("'Only my mentor' visibility needs an active mentorship.")


def list_own(user: User, status: str | None = None) -> list[TrackGoal]:
    _require_student(user)
    stmt = select(TrackGoal).where(TrackGoal.sid == user.id, TrackGoal.status != TrackGoalStatus.delete)
    if status:
        try:
            stmt = stmt.where(TrackGoal.status == TrackGoalStatus(status))
        except ValueError:
            raise BadRequest("status must be todo, in_progress or done.")
    return list(db.session.scalars(stmt.order_by(TrackGoal.deadline, TrackGoal.id)))


def create(user: User, data: GoalCreate) -> TrackGoal:
    _require_student(user)
    visibility = GoalVisibility(data.visibility)
    _visibility_allowed(user.id, visibility)
    active = repo.active_mentorship_for_student(user.id)
    goal = TrackGoal(sid=user.id, mgid=active.id if active else None, title=data.title, description=data.description,
                     deadline=_check_deadline(data.deadline), visibility=visibility, status=TrackGoalStatus.todo,
                     tags=_clean_tags(data.tags))
    db.session.add(goal)
    db.session.commit()
    return goal


def update(user: User, goal_id: int, data: GoalUpdate) -> TrackGoal:
    goal = _own_goal(user, goal_id)
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        raise BadRequest("No changes provided.")
    if fields.get("title"):
        goal.title = fields["title"]
    if "description" in fields:
        goal.description = fields["description"]
    if fields.get("deadline"):
        goal.deadline = _check_deadline(fields["deadline"])
    if fields.get("visibility"):
        visibility = GoalVisibility(fields["visibility"])
        _visibility_allowed(user.id, visibility)
        goal.visibility = visibility
    if fields.get("tags") is not None:
        goal.tags = _clean_tags(fields["tags"])
    db.session.commit()
    return goal


def set_status(user: User, goal_id: int, status: str) -> TrackGoal:
    goal = _own_goal(user, goal_id)
    goal.status = TrackGoalStatus(status)
    db.session.commit()
    return goal


def delete(user: User, goal_id: int) -> None:
    goal = _own_goal(user, goal_id)
    goal.status = TrackGoalStatus.delete
    db.session.commit()


def _mentee_mentorship_ids(mentor_id: int, student_id: int) -> list[int]:
    return list(db.session.scalars(
        select(Mentorship.id).join(Request, Request.id == Mentorship.rid)
        .where(Request.mid == mentor_id, Request.sid == student_id, Mentorship.status == MentorshipStatus.active)))


def visible_for(viewer: User, student_id: int) -> list[TrackGoal]:
    """GET /students/{id}/goals - what a mentor, coordinator or admin may see of one student's goals."""
    student = repo.get_user(student_id)
    if student is None or student.role != UserRole.student:
        raise NotFound("Student not found.")
    stmt = select(TrackGoal).where(TrackGoal.sid == student_id, TrackGoal.status != TrackGoalStatus.delete)
    if viewer.role == UserRole.mentor:
        is_my_mentee = bool(_mentee_mentorship_ids(viewer.id, student_id))
        allowed = list(OPEN_TO_MENTORS) + ([GoalVisibility.mentorship_only] if is_my_mentee else [])
        stmt = stmt.where(TrackGoal.visibility.in_(allowed))
    elif viewer.role in (UserRole.coordinator, UserRole.admin):
        stmt = stmt.where(TrackGoal.visibility != GoalVisibility.private)  # M2 Meeting 5 decision 1
    else:
        raise Forbidden("Students see their own goals at GET /api/goals.")
    return list(db.session.scalars(stmt.order_by(TrackGoal.deadline, TrackGoal.id)))


def open_goals(viewer: User) -> list[TrackGoal]:
    """Goals students opened to all mentors that are not done yet, for mentors/coordinators/admins (shown anonymously)."""
    if viewer.role not in (UserRole.mentor, UserRole.coordinator, UserRole.admin):
        raise Forbidden("Only mentors, coordinators and admins can browse open goals.")
    stmt = select(TrackGoal).where(TrackGoal.visibility.in_(OPEN_TO_MENTORS),
                                   TrackGoal.status.in_([TrackGoalStatus.todo, TrackGoalStatus.in_progress]))
    return list(db.session.scalars(stmt.order_by(TrackGoal.deadline, TrackGoal.id)))

"""Response DTOs ("data transfer objects").

M2 rule: routes return DTOs, never raw models - so the password hash can never
leak, and privacy masking is a single mapping step. Every API response that
contains a user goes through ``user_dto``.

Masking rule (US-02/US-08, M2 C2 "Profile masking"): email and phone are shown to
* the user themself,
* an administrator,
* a student/mentor pair once a request between them has been ACCEPTED.
Everyone else gets ``null``.
"""

from app import repositories as repo
from app.models import Notification, Request, Tag, User, UserRole
from app.utils import iso


def can_see_contact(viewer: User | None, subject: User) -> bool:
    if viewer is None:
        return False
    if viewer.id == subject.id or viewer.role == UserRole.admin:
        return True
    pair = {viewer.role, subject.role}
    if pair == {UserRole.student, UserRole.mentor}:
        sid, mid = (viewer.id, subject.id) if viewer.role == UserRole.student else (subject.id, viewer.id)
        return repo.accepted_request_between(sid, mid)
    return False


def tag_dto(tag: Tag, include_status: bool = False) -> dict:
    out = {"id": tag.id, "name": tag.name, "type": tag.type.value if tag.type else None}
    if include_status:
        out["approved"] = bool(tag.t_status)
    return out


def user_dto(user: User, viewer: User | None = None, active_counts: dict | None = None) -> dict:
    show = can_see_contact(viewer, user)
    out = {
        "id": user.id,
        "role": user.role.value,
        "name": user.name,
        "username": user.username,
        "email": user.email if show else None,
        "phone": user.phone if show else None,
        "photo": user.photo,
        "status": user.status.value,
        "created_at": iso(user.created_at),
        "delete_time": iso(user.delete_time),
        "tags": [
            {**tag_dto(ut.tag), "want_to_learn": ut.want_to_learn, "skill_level": ut.skill_level}
            for ut in user.user_tags if ut.tag is not None and ut.tag.t_status
        ],
        "student": None,
        "mentor": None,
    }
    if user.role == UserRole.student and user.student is not None:
        s = user.student
        out["student"] = {
            "course": s.course.value if s.course else None,
            "courselevel": s.courselevel.value if s.courselevel else None,
            "type": s.type.value if s.type else None,
            "careergoal": s.careergoal,
            "rollno": s.rollno if show else None,
            "mneeds": s.mneeds,
            "skills": s.skills or [],
        }
    if user.role == UserRole.mentor and user.mentor is not None:
        m = user.mentor
        active = (active_counts or {}).get(user.id) if active_counts is not None else repo.count_active_mentorships(user.id)
        active = active or 0
        out["mentor"] = {
            "designation": m.designation,
            "company": m.company,
            "experience": m.experience,
            "industry": m.industry,
            "career_area": m.career_area,
            "support_types": m.support_types or [],
            "bio": m.bio,
            "capacity": m.capacity,
            "pause": m.pause,
            "veri_status": m.veri_status.value if m.veri_status else None,
            "iitm_program": m.iitm_program.value if m.iitm_program else None,
            "level_completed": m.level_completed.value if m.level_completed else None,
            "year_completed": m.year_completed,
            "still_enrolled": m.still_enrolled,
            "linkedin": m.linkedin,
            "active_mentees": active,
            "free_slots": 0 if m.pause else max(0, m.capacity - active),
        }
    return out


def history_dto(entry) -> dict:
    return {
        "from": entry.from_status.value if entry.from_status else None,
        "to": entry.to_status.value,
        "actor": entry.actor_role,
        "at": iso(entry.changed_on),
    }


def request_dto(req: Request, viewer: User, include_message: bool = True) -> dict:
    """Admins and coordinators never see the private request message (M2 Meeting 5, decision 2)."""
    staff = viewer.role in (UserRole.admin, UserRole.coordinator)
    return {
        "id": req.id,
        "sid": req.sid,
        "mid": req.mid,
        "status": req.status.value,
        "created_on": iso(req.created_on),
        "changed_on": iso(req.changed_on),
        "expires_on": iso(req.expires_on),
        "student_message": None if (staff or not include_message) else req.student_message,
        "mentor_response": None if staff else req.mentor_response,
        "req_source": req.req_source.value,
        "assigned_by": req.assigned_by,
        "history": [history_dto(h) for h in req.history],
        "student": user_dto(req.student.user, viewer) if req.student else None,
        "mentor": user_dto(req.mentor.user, viewer) if req.mentor else None,
    }


def mentorship_dto(ms, viewer: User) -> dict:
    req = ms.request
    return {
        "id": ms.id,
        "rid": ms.rid,
        "sid": req.sid,
        "mid": req.mid,
        "status": ms.status.value,
        "start": iso(ms.start),
        "end": iso(ms.end),
        "student_end_requested_at": iso(ms.student_end_requested_at),
        "mentor_end_requested_at": iso(ms.mentor_end_requested_at),
        "assigned_by": req.assigned_by,
        "student": user_dto(req.student.user, viewer),
        "mentor": user_dto(req.mentor.user, viewer),
    }


def notification_dto(n: Notification) -> dict:
    return {
        "id": n.id,
        "message": n.message,
        "link": n.link,
        "read": n.marked_on is not None,
        "created_at": iso(n.created_at),
        "rid": n.rid,
    }


# =====================================================================================
# Sprint 2 DTOs
# =====================================================================================

def _brief(user: User | None) -> dict | None:
    """Name-level summary of a mentorship partner (contact details are in user_dto)."""
    return {"id": user.id, "name": user.name, "role": user.role.value} if user else None


def goal_dto(goal, anonymous: bool = False) -> dict:
    """anonymous=True hides which student owns the goal (open goals shown to all mentors)."""
    return {
        "id": goal.id,
        "student_id": None if anonymous else goal.sid,
        "student_alias": f"Student #{goal.sid}" if anonymous else None,
        "mentoring_id": None if anonymous else goal.mgid,
        "title": goal.title,
        "description": goal.description,
        "status": goal.status.value,
        "deadline": goal.deadline.date().isoformat() if goal.deadline else None,
        "visibility": goal.visibility.value if goal.visibility else None,
        "tags": goal.tags or [],
        "created_on": iso(goal.created_on),
    }


def slot_dto(slot, session=None) -> dict:
    booking = None
    if session is not None:
        booking = "pending" if session.status.value in ("pending",) else "booked"
    return {
        "id": slot.id,
        "mentor_id": slot.mid,
        "start_time": iso(slot.start_time),
        "end_time": iso(slot.end_time),
        "status": slot.status.value,
        "booking": booking,
        "session_id": session.id if session is not None else None,
    }


def action_dto(item, ms) -> dict:
    role = (lambda uid: None if uid is None else ("student" if uid == ms.request.sid else "mentor"))
    return {
        "id": item.id,
        "session_id": item.session_id,
        "item": item.item,
        "description": item.description,
        "done": bool(item.status),
        "assigned_to": role(item.assigned_to),
        "assigned_to_user": item.assigned_to,
        "created_by": role(item.created_by),
        "created_by_user": item.created_by,
    }


def session_dto(s, viewer: User) -> dict:
    from app.extensions import db
    from app.models import Mentorship, SessionActionItem
    ms = db.session.get(Mentorship, s.mgid)
    items = db.session.query(SessionActionItem).filter(SessionActionItem.session_id == s.id).order_by(SessionActionItem.id).all()
    return {
        "id": s.id,
        "mentoring_id": s.mgid,
        "slot_id": s.available_id,
        "status": s.status.value,
        "start_time": iso(s.start_time),
        "end_time": iso(s.end_time),
        "notes": s.notes,
        "mentor_response": s.mentor_response,
        "student": _brief(ms.request.student.user),
        "mentor": _brief(ms.request.mentor.user),
        "action_items": [action_dto(i, ms) for i in items],
    }


def feedback_dto(f, viewer: User) -> dict:
    """The giver is shown only to the giver themself; receivers and staff see the feedback anonymously."""
    own = f.giver_id == viewer.id
    return {
        "id": f.id,
        "kind": f.kind.value,
        "mentoring_id": f.mgid if (own or f.receiver_id == viewer.id) else None,
        "session_id": f.session_id,
        "scores": {"communication": f.communication_rating, "helpfulness": f.helpfulness_rating,
                   "preparedness": f.preparedness_rating},
        "rating": f.rating,
        "comments": f.comments,
        "is_public": bool(f.is_public),
        "given_by_me": own,
        "giver_id": f.giver_id if own else None,
        "receiver_id": f.receiver_id if (own or f.receiver_id == viewer.id) else None,
        "created_on": iso(f.created_on),
    }


def platform_feedback_dto(p) -> dict:
    return {"id": p.id, "category": p.category, "rating": p.rating, "comments": p.comments, "created_on": iso(p.created_on)}


def report_dto(r, admin_view: bool) -> dict:
    """Reporters see the status of their report but never the investigation notes (M1 US-15 AC 5)."""
    out = {
        "id": r.id,
        "category": r.category.value,
        "status": r.status.value if r.status else None,
        "description": r.description,
        "reported_user_id": r.reported_user,
        "mentoring_id": r.mgid,
        "attachment": r.attachment,
        "created_on": iso(r.created_on),
        "changed_on": iso(r.changed_on),
    }
    if admin_view:
        out.update({"reporter_id": None if r.keep_anonymous else r.reporter, "keep_anonymous": bool(r.keep_anonymous),
                    "actions": r.actions})
    return out


def anonymous_student_dto(u: User) -> dict:
    """Unmatched students for coordinators: no name, email, phone or roll number (anonymous until matched)."""
    s = u.student
    return {
        "student_id": u.id,
        "alias": f"Student #{u.id}",
        "interests": [ut.tag.name for ut in u.user_tags if ut.tag and ut.tag.t_status],
        "courselevel": s.courselevel.value if s and s.courselevel else None,
        "course": s.course.value if s and s.course else None,
        "needs": s.mneeds if s else None,
        "skills": (s.skills or []) if s else [],
    }

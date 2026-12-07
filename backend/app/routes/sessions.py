"""C9 Sessions, C10 Action items and C11 Feedback routes (US-12)."""

from flask import Blueprint, jsonify, request

from app.extensions import db
from app.models import Mentorship
from app.schemas import (
    ActionItemCreate, ActionItemStatus, FeedbackEdit, FeedbackScores, FinalFeedbackIn, PlatformFeedbackIn, SessionBook,
    SessionDecline, SessionLog, SessionNotes, SessionReschedule,
)
from app.security import current_user, login_required, roles_required
from app.services import feedback_service, session_service
from app.services.dto import action_dto, feedback_dto, platform_feedback_dto, session_dto
from app.utils import parse_body

bp = Blueprint("sessions", __name__, url_prefix="/api")


def _s(s):
    return jsonify(session_dto(s, current_user()))


# ---------------- C9 Sessions ----------------

@bp.get("/sessions")
@login_required
def list_sessions():
    user = current_user()
    return jsonify([session_dto(s, user) for s in session_service.list_for(user, request.args.get("status") or None)])


@bp.post("/sessions")
@login_required
def book_session():
    return jsonify(session_dto(session_service.book(current_user(), parse_body(SessionBook).slot_id), current_user())), 201


@bp.post("/sessions/log")
@login_required
def log_session():
    d = parse_body(SessionLog)
    s = session_service.log_past(current_user(), d.mentoring_id, d.start_time, d.duration_minutes, d.notes)
    return jsonify(session_dto(s, current_user())), 201


@bp.get("/sessions/<int:session_id>")
@login_required
def get_session(session_id):
    return _s(session_service.get_for(current_user(), session_id))


@bp.post("/sessions/<int:session_id>/confirm")
@login_required
def confirm_session(session_id):
    return _s(session_service.respond(current_user(), session_id, True))


@bp.post("/sessions/<int:session_id>/decline")
@login_required
def decline_session(session_id):
    return _s(session_service.respond(current_user(), session_id, False, parse_body(SessionDecline).reason))


@bp.post("/sessions/<int:session_id>/cancel")
@login_required
def cancel_session(session_id):
    return _s(session_service.cancel(current_user(), session_id))


@bp.post("/sessions/<int:session_id>/reschedule")
@login_required
def reschedule_session(session_id):
    return _s(session_service.reschedule(current_user(), session_id, parse_body(SessionReschedule).slot_id))


@bp.put("/sessions/<int:session_id>/notes")
@login_required
def session_notes(session_id):
    return _s(session_service.add_notes(current_user(), session_id, parse_body(SessionNotes).notes))


# ---------------- C10 Action items ----------------

def _a(item):
    s = session_service.get_for(current_user(), item.session_id)
    return action_dto(item, db.session.get(Mentorship, s.mgid))


@bp.get("/sessions/<int:session_id>/actions")
@login_required
def list_actions(session_id):
    return jsonify([_a(i) for i in session_service.list_items(current_user(), session_id)])


@bp.post("/sessions/<int:session_id>/actions")
@login_required
def add_action(session_id):
    d = parse_body(ActionItemCreate)
    return jsonify(_a(session_service.add_item(current_user(), session_id, d.item, d.assigned_to, d.description))), 201


@bp.get("/actions")
@login_required
def my_actions():
    return jsonify([_a(i) for i in session_service.my_items(current_user())])


@bp.patch("/actions/<int:item_id>/status")
@login_required
def action_status(item_id):
    return jsonify(_a(session_service.set_item_status(current_user(), item_id, parse_body(ActionItemStatus).done)))


@bp.delete("/actions/<int:item_id>")
@login_required
def delete_action(item_id):
    session_service.delete_item(current_user(), item_id)
    return jsonify({"message": "Action item deleted.", "id": item_id})


# ---------------- C11 Feedback ----------------

@bp.post("/sessions/<int:session_id>/feedback")
@roles_required("student", "mentor")
def session_feedback(session_id):
    f = feedback_service.give_session(current_user(), session_id, parse_body(FeedbackScores))
    return jsonify(feedback_dto(f, current_user())), 201


@bp.post("/mentoring/<int:mentoring_id>/feedback")
@roles_required("student", "mentor")
def final_feedback(mentoring_id):
    f = feedback_service.give_final(current_user(), mentoring_id, parse_body(FinalFeedbackIn))
    return jsonify(feedback_dto(f, current_user())), 201


@bp.put("/feedback/<int:feedback_id>")
@login_required
def edit_feedback(feedback_id):
    return jsonify(feedback_dto(feedback_service.edit(current_user(), feedback_id, parse_body(FeedbackEdit)), current_user()))


@bp.get("/feedback/mine")
@login_required
def my_feedback():
    user = current_user()
    data = feedback_service.mine(user)
    return jsonify({k: [feedback_dto(f, user) for f in v] for k, v in data.items()})


@bp.get("/mentors/<int:mentor_id>/feedback")
@roles_required("student", "coordinator", "admin")
def mentor_public_feedback(mentor_id):
    user = current_user()
    return jsonify([feedback_dto(f, user) for f in feedback_service.public_for_mentor(mentor_id)])


@bp.get("/admin/feedback")
@roles_required("admin", "coordinator")
def staff_feedback():
    user = current_user()
    return jsonify([feedback_dto(f, user) for f in feedback_service.all_for_staff(user)])


@bp.post("/platform-feedback")
@login_required
def platform_feedback():
    return jsonify(platform_feedback_dto(feedback_service.platform_create(parse_body(PlatformFeedbackIn)))), 201


@bp.get("/platform-feedback")
@roles_required("admin", "coordinator")
def platform_feedback_list():
    return jsonify([platform_feedback_dto(p) for p in feedback_service.platform_list()])

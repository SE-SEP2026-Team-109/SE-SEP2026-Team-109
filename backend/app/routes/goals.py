"""C7 Goals (US-10) and C8 Availability (US-16) routes."""

from flask import Blueprint, jsonify, request

from app.schemas import GoalCreate, GoalStatusUpdate, GoalUpdate, SlotIn
from app.security import current_user, login_required, roles_required
from app.services import availability_service, goal_service
from app.services.dto import goal_dto, slot_dto
from app.utils import parse_body

bp = Blueprint("goals", __name__, url_prefix="/api")


# ---------------- C7 Goals ----------------

@bp.get("/goals")
@login_required
def my_goals():
    return jsonify([goal_dto(g) for g in goal_service.list_own(current_user(), request.args.get("status") or None)])


@bp.post("/goals")
@login_required
def create_goal():
    return jsonify(goal_dto(goal_service.create(current_user(), parse_body(GoalCreate)))), 201


@bp.put("/goals/<int:goal_id>")
@login_required
def update_goal(goal_id):
    return jsonify(goal_dto(goal_service.update(current_user(), goal_id, parse_body(GoalUpdate))))


@bp.patch("/goals/<int:goal_id>/status")
@login_required
def goal_status(goal_id):
    return jsonify(goal_dto(goal_service.set_status(current_user(), goal_id, parse_body(GoalStatusUpdate).status)))


@bp.delete("/goals/<int:goal_id>")
@login_required
def delete_goal(goal_id):
    goal_service.delete(current_user(), goal_id)
    return jsonify({"message": "Goal deleted.", "id": goal_id})


@bp.get("/goals/open")
@roles_required("mentor", "coordinator", "admin")
def open_goals():
    return jsonify([goal_dto(g, anonymous=True) for g in goal_service.open_goals(current_user())])


@bp.get("/students/<int:student_id>/goals")
@roles_required("mentor", "coordinator", "admin")
def student_goals(student_id):
    return jsonify([goal_dto(g) for g in goal_service.visible_for(current_user(), student_id)])


# ---------------- C8 Availability ----------------

def _slot(slot):
    return slot_dto(slot, availability_service.holding_session(slot))


@bp.get("/availability")
@roles_required("mentor")
def my_slots():
    return jsonify([_slot(s) for s in availability_service.list_own(current_user())])


@bp.post("/availability")
@roles_required("mentor")
def add_slot():
    return jsonify(_slot(availability_service.create(current_user(), parse_body(SlotIn)))), 201


@bp.put("/availability/<int:slot_id>")
@roles_required("mentor")
def update_slot(slot_id):
    return jsonify(_slot(availability_service.update(current_user(), slot_id, parse_body(SlotIn))))


@bp.delete("/availability/<int:slot_id>")
@roles_required("mentor")
def remove_slot(slot_id):
    availability_service.remove(current_user(), slot_id)
    return jsonify({"message": "Slot removed.", "id": slot_id})


@bp.get("/mentors/<int:mentor_id>/availability")
@login_required
def mentor_slots(mentor_id):
    return jsonify([slot_dto(s) for s in availability_service.for_mentee(current_user(), mentor_id)])

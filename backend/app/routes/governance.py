"""C12 Reports (US-15), C14 Account lifecycle (US-14) and C15 Insights & matching (US-11) routes."""

from flask import Blueprint, jsonify, request

from app.errors import BadRequest
from app.schemas import DeletionRequestIn, ReportAdminUpdate, ReportCreate, UserStatusUpdate
from app.security import current_user, login_required, roles_required
from app.services import account_service, insights_service, report_service
from app.services.dto import anonymous_student_dto, report_dto, user_dto
from app.utils import iso, parse_body

bp = Blueprint("governance", __name__, url_prefix="/api")


# ---------------- C12 Reports ----------------

@bp.post("/reports")
@login_required
def create_report():
    return jsonify(report_dto(report_service.create(current_user(), parse_body(ReportCreate)), admin_view=False)), 201


@bp.get("/reports/mine")
@login_required
def my_reports():
    return jsonify([report_dto(r, admin_view=False) for r in report_service.mine(current_user())])


@bp.get("/admin/reports")
@roles_required("admin")
def admin_reports():
    return jsonify([report_dto(r, admin_view=True) for r in report_service.admin_list(request.args.get("status") or None)])


@bp.patch("/admin/reports/<int:report_id>")
@roles_required("admin")
def admin_update_report(report_id):
    return jsonify(report_dto(report_service.admin_update(report_id, parse_body(ReportAdminUpdate)), admin_view=True))


# ---------------- C14 Account lifecycle ----------------

@bp.get("/account/deletion-impact")
@login_required
def deletion_impact():
    return jsonify(account_service.impact(current_user()))


@bp.post("/account/deletion-request")
@login_required
def deletion_request():
    result = account_service.request_deletion(current_user(), parse_body(DeletionRequestIn).confirm)
    return jsonify({"status": result["status"], "delete_time": iso(result["delete_time"]),
                    "anonymise_after": iso(result["anonymise_after"]),
                    "message": "Your account is scheduled for deletion. You have been signed out."})


@bp.patch("/admin/users/<int:user_id>/status")
@roles_required("admin")
def admin_user_status(user_id):
    d = parse_body(UserStatusUpdate)
    admin = current_user()
    return jsonify(user_dto(account_service.set_status(admin, user_id, d.status, d.reason), admin))


# ---------------- C15 Insights and matching ----------------

@bp.get("/insights/stats")
@roles_required("admin")  # M1 US-11 AC: "strictly accessible only to Administrator roles"
def insights_stats():
    data = insights_service.stats()
    data["generated_at"] = iso(data["generated_at"])
    return jsonify(data)


@bp.get("/insights/supply-demand")
@roles_required("admin", "coordinator")
def insights_supply_demand():
    return jsonify(insights_service.supply_demand())


@bp.get("/insights/stuck-requests")
@roles_required("admin", "coordinator")
def insights_stuck():
    return jsonify(insights_service.stuck_requests())


@bp.get("/matching/students")
@roles_required("admin", "coordinator")
def matching_students():
    return jsonify([anonymous_student_dto(u) for u in insights_service.unmatched_students()])


@bp.get("/matching/candidates")
@roles_required("admin", "coordinator")
def matching_candidates():
    try:
        student_id = int(request.args.get("student", ""))
    except ValueError:
        raise BadRequest("Give the student id as ?student=<id>.")
    viewer = current_user()
    student, cands = insights_service.candidates(student_id)
    return jsonify({"student": anonymous_student_dto(student),
                    "candidates": [{**user_dto(m, viewer), "match_score": score, "shared_tags": shared}
                                   for m, score, shared in cands]})

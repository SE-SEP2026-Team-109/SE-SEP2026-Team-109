"""C12 Reports (US-15: report inappropriate behaviour).

Rules (M1 US-15, M2 C12, M2 Meeting 8):
* any signed-in student, mentor or coordinator can report another user, optionally linked to a
  mentorship they are part of; a category and a description of at least 20 characters are required;
* reports are visible only to administrators, who set the status and record the action taken;
* the reporter can see the status of their own reports but never the investigation notes;
* the reporter is told when the status changes; the reported user is not notified by the API.
"""

from sqlalchemy import select

from app import repositories as repo
from app.errors import BadRequest, Forbidden, NotFound
from app.extensions import db
from app.models import ReportCategory, ReportStatus, ReportUser, User, UserRole
from app.schemas import ReportAdminUpdate, ReportCreate
from app.services.common import participant_mentorship
from app.services.notification_service import notify, notify_role


def create(user: User, data: ReportCreate) -> ReportUser:
    if user.role == UserRole.admin:
        raise Forbidden("Administrators handle reports; they do not file them.")
    if data.reported_user_id == user.id:
        raise BadRequest("You cannot report yourself.")
    if repo.get_user(data.reported_user_id) is None:
        raise NotFound("The user you are reporting was not found.")
    mgid = None
    if data.mentoring_id is not None:
        ms = participant_mentorship(user, data.mentoring_id)  # 404 unless the reporter is part of it
        if data.reported_user_id not in (ms.request.sid, ms.request.mid):
            raise BadRequest("The reported user is not part of that mentorship.")
        mgid = ms.id
    report = ReportUser(reporter=user.id, reported_user=data.reported_user_id, mgid=mgid,
                        category=ReportCategory(data.category), description=data.description,
                        attachment=data.attachment, keep_anonymous=data.keep_anonymous, status=ReportStatus.pending)
    db.session.add(report)
    notify_role(UserRole.admin, "A new report needs review", "/admin/dashboard?tab=reports")
    db.session.commit()
    return report


def mine(user: User) -> list[ReportUser]:
    return list(db.session.scalars(select(ReportUser).where(ReportUser.reporter == user.id).order_by(ReportUser.created_on.desc())))


def admin_list(status: str | None = None) -> list[ReportUser]:
    stmt = select(ReportUser)
    if status:
        try:
            stmt = stmt.where(ReportUser.status == ReportStatus(status))
        except ValueError:
            raise BadRequest("status must be pending, in_review, resolved or dismissed.")
    return list(db.session.scalars(stmt.order_by(ReportUser.created_on.desc())))


def admin_update(report_id: int, data: ReportAdminUpdate) -> ReportUser:
    report = db.session.get(ReportUser, report_id)
    if report is None:
        raise NotFound("Report not found.")
    old = report.status
    report.status = ReportStatus(data.status)
    if data.actions is not None:
        report.actions = data.actions
    if old != report.status:
        notify(report.reporter, f"Your report #{report.id} is now: {report.status.value.replace('_', ' ')}", "/account")
    db.session.commit()
    return report

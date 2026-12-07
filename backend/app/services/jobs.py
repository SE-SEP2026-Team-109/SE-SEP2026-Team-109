"""C16 Scheduler jobs (M2 C16 table).

| Job                     | M2 frequency | What it does                                                          |
|-------------------------|--------------|-----------------------------------------------------------------------|
| expire requests         | daily        | pending past expires_on -> expired (actor System), both notified      |
| stuck-request reminder  | daily        | remind the mentor 5 days and again 1 day before a request expires     |
| complete sessions       | hourly       | scheduled sessions past their end time -> completed                   |
| auto-end mentorships    | daily        | one side asked to end and the other did not respond in 15 days        |
| purge accounts          | daily        | anonymise accounts 30 days after a deletion request                   |

How they run:
* ``flask --app app run-jobs``       runs every job once (use with cron / Windows Task Scheduler), or
* ``flask --app app run-scheduler``  a separate long-running process that runs them every hour.
Request expiry is ALSO checked lazily before every request operation, so it is always correct.
No scheduler thread is started inside the web server: Flask's auto-reloader would run every job twice.
"""

from datetime import timedelta

from sqlalchemy import select

from app.extensions import db
from app.models import Request, RequestStatus, utcnow
from app.services import account_service, mentoring_service, request_service, session_service
from app.services.notification_service import notify

FIRST_REMINDER_DAYS, LAST_REMINDER_DAYS = 5, 1


def send_reminders() -> int:
    """Remind mentors about pending requests: once at <=5 days left, once more at <=1 day left (M2 C16)."""
    now = utcnow()
    sent = 0
    for req in db.session.scalars(select(Request).where(Request.status == RequestStatus.pending, Request.expires_on > now)):
        days_left = (req.expires_on - now).total_seconds() / 86400
        first_due = days_left <= FIRST_REMINDER_DAYS and req.reminded_on is None
        last_window = req.expires_on - timedelta(days=LAST_REMINDER_DAYS)
        last_due = days_left <= LAST_REMINDER_DAYS and req.reminded_on is not None and req.reminded_on < last_window
        if first_due or last_due:
            left = max(1, int(days_left + 0.999))
            notify(req.mid, f"A student's mentoring request expires in {left} day(s). Please accept or decline it.",
                   f"/mentor/requests/{req.id}", req.id)
            req.reminded_on = now
            sent += 1
    if sent:
        db.session.commit()
    return sent


def run_all() -> dict:
    return {
        "expired_requests": request_service.expire_due_requests(),
        "reminders_sent": send_reminders(),
        "completed_sessions": session_service.complete_due(),
        "auto_ended_mentorships": mentoring_service.auto_end_due(),
        "anonymised_accounts": account_service.purge_due(),
    }

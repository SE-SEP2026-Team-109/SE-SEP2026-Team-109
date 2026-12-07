"""Sprint 2: C12 Reports (US-15), C14 Account lifecycle (US-14), C15 Insights (US-11), C16 jobs (US-09)."""

from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Request, User, utcnow
from tests.conftest import MSG, auth, login_as, matched_pair


def _messages(client, h):
    return [n["message"] for n in client.get("/api/notifications", headers=h).get_json()]


REPORT = {"category": "mentor_stopped_replying", "description": "My mentor has not replied to my last three messages."}


# ---------------- C12 Reports ----------------

def test_report_flow_admin_only_and_reporter_sees_status(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    _, aemail = make.staff("admin")
    ha = login_as(client, aemail)
    r = client.post("/api/reports", headers=hs, json={**REPORT, "reported_user_id": mid, "mentoring_id": msid, "attachment": "chat.png"})
    assert r.status_code == 201 and r.get_json()["status"] == "pending" and "actions" not in r.get_json()
    rid = r.get_json()["id"]
    assert any("new report" in m for m in _messages(client, ha))
    assert client.get("/api/admin/reports", headers=hs).status_code == 403  # visible only to admins
    r = client.patch(f"/api/admin/reports/{rid}", headers=ha, json={"status": "resolved", "actions": "Spoke to the mentor; warning issued."})
    assert r.status_code == 200 and r.get_json()["actions"].startswith("Spoke")
    mine = client.get("/api/reports/mine", headers=hs).get_json()
    assert mine[0]["status"] == "resolved" and "actions" not in mine[0]  # no investigation details for the reporter
    assert any("is now: resolved" in m for m in _messages(client, hs))


def test_report_validation(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    assert client.post("/api/reports", headers=hs, json={**REPORT, "reported_user_id": sid}).status_code == 400  # self
    assert client.post("/api/reports", headers=hs, json={**REPORT, "reported_user_id": 99999}).status_code == 404
    assert client.post("/api/reports", headers=hs, json={**REPORT, "reported_user_id": mid, "description": "too short"}).status_code == 400
    assert client.post("/api/reports", headers=hs, json={**REPORT, "reported_user_id": mid, "category": "rude"}).status_code == 400
    _, outsider = make.student()
    assert client.post("/api/reports", headers=login_as(client, outsider),
                       json={**REPORT, "reported_user_id": mid, "mentoring_id": msid}).status_code == 404
    _, aemail = make.staff("admin")
    ha = login_as(client, aemail)
    assert client.post("/api/reports", headers=ha, json={**REPORT, "reported_user_id": mid}).status_code == 403
    assert client.patch("/api/admin/reports/99999", headers=ha, json={"status": "resolved"}).status_code == 404
    assert client.get("/api/admin/reports?status=open", headers=ha).status_code == 400


def test_anonymous_report_hides_reporter_from_admin(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    _, aemail = make.staff("admin")
    client.post("/api/reports", headers=hs, json={**REPORT, "reported_user_id": mid, "keep_anonymous": True})
    rep = client.get("/api/admin/reports", headers=login_as(client, aemail)).get_json()[0]
    assert rep["reporter_id"] is None and rep["keep_anonymous"] is True


# ---------------- C14 Account lifecycle ----------------

def test_deletion_shows_impact_requires_confirmation_and_cascades(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    impact = client.get("/api/account/deletion-impact", headers=hs).get_json()
    assert impact["active_mentorships"] == 1 and impact["retention_days"] == 30 and impact["consequences"]
    assert client.post("/api/account/deletion-request", headers=hs, json={"confirm": False}).status_code == 400
    assert client.get("/api/auth/me", headers=hs).status_code == 200  # nothing changed without confirmation
    r = client.post("/api/account/deletion-request", headers=hs, json={"confirm": True})
    assert r.status_code == 200 and r.get_json()["status"] == "to_be_deleted"
    assert client.get("/api/auth/me", headers=hs).status_code == 401  # signed out immediately
    assert client.get("/api/mentoring", headers=hm).get_json() == []  # mentorship ended
    assert any("account was deleted" in m for m in _messages(client, hm))


def test_purge_job_anonymises_after_30_days_keeping_records(app, client, make):
    sid, semail = make.student()
    mid, _ = make.mentor()
    hs = login_as(client, semail)
    rid = client.post("/api/requests", headers=hs, json={"mentor_id": mid, "student_message": MSG}).get_json()["id"]
    client.post("/api/account/deletion-request", headers=hs, json={"confirm": True})
    out = app.test_cli_runner().invoke(args=["run-jobs"]).output
    assert "'anonymised_accounts': 0" in out  # still inside the retention period
    with app.app_context():
        u = db.session.get(User, sid)
        u.delete_time = utcnow() - timedelta(days=31)
        db.session.commit()
    assert "'anonymised_accounts': 1" in app.test_cli_runner().invoke(args=["run-jobs"]).output
    with app.app_context():
        u = db.session.get(User, sid)
        req = db.session.get(Request, rid)
        assert u.name == "Deleted user" and u.email.endswith("@anonymised.invalid") and u.phone is None
        assert req is not None and req.student_message == "[removed]"  # record kept, content removed


def test_admin_blacklist_cascades_and_reactivate(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    s2, e2 = make.student()
    h2 = login_as(client, e2)
    rid = client.post("/api/requests", headers=h2, json={"mentor_id": mid, "student_message": MSG}).get_json()["id"]
    _, aemail = make.staff("admin")
    ha = login_as(client, aemail)
    r = client.patch(f"/api/admin/users/{mid}/status", headers=ha, json={"status": "blacklisted", "reason": "Repeated reports"})
    assert r.status_code == 200 and r.get_json()["status"] == "blacklisted"
    req = client.get(f"/api/requests/{rid}", headers=h2).get_json()
    assert req["status"] == "closed_by_admin" and req["history"][-1]["actor"] == "Admin"  # M1 edge case 3
    assert client.get("/api/mentoring", headers=hs).get_json() == []
    assert any("admin action" in m for m in _messages(client, h2))
    assert client.get("/api/auth/me", headers=hm).status_code == 401
    assert client.patch(f"/api/admin/users/{mid}/status", headers=ha, json={"status": "blacklisted"}).status_code == 409
    assert client.patch(f"/api/admin/users/{mid}/status", headers=ha, json={"status": "active"}).status_code == 200


def test_admin_status_rules(client, make):
    sid, semail = make.student()
    aid, aemail = make.staff("admin")
    ha = login_as(client, aemail)
    assert client.patch(f"/api/admin/users/{aid}/status", headers=ha, json={"status": "deactive"}).status_code == 403
    assert client.patch(f"/api/admin/users/{sid}/status", headers=ha, json={"status": "deleted"}).status_code == 400
    assert client.patch("/api/admin/users/99999/status", headers=ha, json={"status": "deactive"}).status_code == 404
    assert client.patch(f"/api/admin/users/{sid}/status", headers=login_as(client, semail), json={"status": "active"}).status_code == 403


# ---------------- C15 Insights and matching ----------------

def test_stats_admin_only_and_no_message_content(seeded):
    ha = auth(seeded, "admin@mentorconnect.demo")
    r = seeded.get("/api/insights/stats", headers=ha)
    body = r.get_json()
    assert r.status_code == 200 and body["users"]["students"] == 5 and body["mentorships"]["active"] == 2
    assert body["requests"]["accepted"] == 2 and body["requests"]["acceptance_rate"] is not None
    assert "student_message" not in str(body) and "Priya" not in str(body)
    assert seeded.get("/api/insights/stats", headers=auth(seeded, "coordinator@mentorconnect.demo")).status_code == 403  # US-11 AC 1


def test_supply_demand_and_stuck_requests(seeded):
    hc = auth(seeded, "coordinator@mentorconnect.demo")
    rows = seeded.get("/api/insights/supply-demand", headers=hc).get_json()
    assert rows and {"area", "demand", "free_places", "gap"} <= set(rows[0])
    stuck = seeded.get("/api/insights/stuck-requests", headers=hc).get_json()
    assert all(set(s) == {"id", "status", "age_days", "days_left", "reminded"} for s in stuck)
    assert any(s["age_days"] >= 7 for s in stuck)
    assert seeded.get("/api/insights/stuck-requests", headers=auth(seeded, "student@mentorconnect.demo")).status_code == 403


def test_matching_students_anonymous_and_candidates(seeded):
    hc = auth(seeded, "coordinator@mentorconnect.demo")
    students = seeded.get("/api/matching/students", headers=hc).get_json()
    assert students and all("name" not in s and "email" not in s for s in students)
    aarav = next(s for s in students if "Data Science" in s["interests"])
    r = seeded.get(f"/api/matching/candidates?student={aarav['student_id']}", headers=hc)
    cands = r.get_json()["candidates"]
    assert r.status_code == 200 and cands[0]["match_score"] >= 1 and all(c["mentor"]["free_slots"] > 0 for c in cands)
    assert seeded.get("/api/matching/candidates?student=abc", headers=hc).status_code == 400
    assert seeded.get("/api/matching/candidates?student=99999", headers=hc).status_code == 404


# ---------------- C16 Scheduler (US-09) ----------------

def test_reminders_five_days_and_one_day_before_expiry(app, client, make):
    sid, semail = make.student()
    mid, memail = make.mentor()
    rid = client.post("/api/requests", headers=login_as(client, semail), json={"mentor_id": mid, "student_message": MSG}).get_json()["id"]
    runner = app.test_cli_runner()
    assert "'reminders_sent': 0" in runner.invoke(args=["run-jobs"]).output  # 14 days left: no reminder yet
    with app.app_context():
        db.session.get(Request, rid).expires_on = utcnow() + timedelta(days=4)
        db.session.commit()
    assert "'reminders_sent': 1" in runner.invoke(args=["run-jobs"]).output
    assert "'reminders_sent': 0" in runner.invoke(args=["run-jobs"]).output  # not repeated
    with app.app_context():  # simulate 3.5 days passing: move BOTH the expiry and the first reminder back in time
        req = db.session.get(Request, rid)
        req.expires_on = utcnow() + timedelta(hours=12)
        req.reminded_on = utcnow() - timedelta(days=3, hours=12)
        db.session.commit()
    assert "'reminders_sent': 1" in runner.invoke(args=["run-jobs"]).output  # final reminder
    assert sum("expires in" in m for m in _messages(client, login_as(client, memail))) == 2


def test_expiry_refunds_quota_and_notifies_both(app, client, make):
    sid, semail = make.student()
    mid, memail = make.mentor()
    hs = login_as(client, semail)
    rid = client.post("/api/requests", headers=hs, json={"mentor_id": mid, "student_message": MSG}).get_json()["id"]
    with app.app_context():
        db.session.get(Request, rid).expires_on = utcnow() - timedelta(minutes=1)
        db.session.commit()
    assert "'expired_requests': 1" in app.test_cli_runner().invoke(args=["run-jobs"]).output
    assert any("expired" in m for m in _messages(client, hs))  # student notified (US-09 M)
    assert any("expired" in m for m in _messages(client, login_as(client, memail)))  # mentor notified
    assert client.post("/api/requests", headers=hs, json={"mentor_id": mid, "student_message": MSG}).status_code == 201


@pytest.mark.parametrize("method,url", [
    ("get", "/api/goals"), ("post", "/api/goals"), ("get", "/api/availability"), ("post", "/api/sessions"),
    ("get", "/api/sessions"), ("post", "/api/sessions/log"), ("get", "/api/actions"), ("get", "/api/feedback/mine"),
    ("post", "/api/platform-feedback"), ("post", "/api/reports"), ("get", "/api/reports/mine"),
    ("get", "/api/account/deletion-impact"), ("post", "/api/account/deletion-request"), ("get", "/api/insights/stats"),
    ("get", "/api/matching/students"), ("get", "/api/admin/reports"), ("patch", "/api/admin/users/1/status"),
])
def test_sprint2_endpoints_require_token(client, method, url):
    assert getattr(client, method)(url, json={}).status_code == 401

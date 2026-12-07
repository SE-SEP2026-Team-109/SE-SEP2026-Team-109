"""Sprint 2: C9 Sessions, C10 Action items, C11 Feedback (US-12) and session notifications (US-13, US-16)."""

from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import Feedback, MentoringSession, utcnow
from tests.conftest import future, login_as, matched_pair


def _slot(client, hm, days=2, offset=0):
    s, e = future(days, hour_offset=offset)
    return client.post("/api/availability", headers=hm, json={"start_time": s, "end_time": e}).get_json()["id"]


def _past_session(client, hs, msid, days_ago=1):
    start = (datetime.now(timezone.utc) - timedelta(days=days_ago)).replace(microsecond=0, tzinfo=None).isoformat() + "Z"
    r = client.post("/api/sessions/log", headers=hs, json={"mentoring_id": msid, "start_time": start, "duration_minutes": 45,
                                                         "notes": "Reviewed my portfolio and next steps."})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["id"]


def _messages(client, h):
    return [n["message"] for n in client.get("/api/notifications", headers=h).get_json()]


# ---------------- C9 Sessions ----------------

def test_book_confirm_and_notifications(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    slot = _slot(client, hm)
    r = client.post("/api/sessions", headers=hs, json={"slot_id": slot})
    assert r.status_code == 201 and r.get_json()["status"] == "pending"
    sess = r.get_json()["id"]
    assert any("requested a session" in m for m in _messages(client, hm))
    assert client.post(f"/api/sessions/{sess}/confirm", headers=hs).status_code == 403  # only the mentor confirms
    r = client.post(f"/api/sessions/{sess}/confirm", headers=hm)
    assert r.status_code == 200 and r.get_json()["status"] == "scheduled"
    assert any("is confirmed" in m for m in _messages(client, hs))
    assert client.post(f"/api/sessions/{sess}/confirm", headers=hm).status_code == 409


def test_booking_rules(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    _, lonely = make.student()
    slot = _slot(client, hm)
    assert client.post("/api/sessions", headers=login_as(client, lonely), json={"slot_id": slot}).status_code == 409  # no mentorship
    _, other_mentor = make.mentor()
    foreign = _slot(client, login_as(client, other_mentor))
    assert client.post("/api/sessions", headers=hs, json={"slot_id": foreign}).status_code == 403
    assert client.post("/api/sessions", headers=hs, json={"slot_id": 99999}).status_code == 404
    assert client.post("/api/sessions", headers=hm, json={"slot_id": slot}).status_code == 403  # mentors do not book
    assert client.post("/api/sessions", headers=hs, json={"slot_id": slot}).status_code == 201
    assert client.post("/api/sessions", headers=hs, json={"slot_id": slot}).status_code == 409  # no double booking


def test_decline_frees_the_slot_for_a_new_booking(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    slot = _slot(client, hm)
    sess = client.post("/api/sessions", headers=hs, json={"slot_id": slot}).get_json()["id"]
    r = client.post(f"/api/sessions/{sess}/decline", headers=hm, json={"reason": "Travelling that day"})
    assert r.get_json()["status"] == "declined" and r.get_json()["mentor_response"] == "Travelling that day"
    assert client.post("/api/sessions", headers=hs, json={"slot_id": slot}).status_code == 201  # slot reusable


def test_cancel_by_either_side_notifies_the_other(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    sess = client.post("/api/sessions", headers=hs, json={"slot_id": _slot(client, hm)}).get_json()["id"]
    client.post(f"/api/sessions/{sess}/confirm", headers=hm)
    r = client.post(f"/api/sessions/{sess}/cancel", headers=hm)
    assert r.get_json()["status"] == "cancelled" and r.get_json()["slot_id"] is None
    assert any("cancelled the session" in m for m in _messages(client, hs))  # US-16 AC 5
    assert client.post(f"/api/sessions/{sess}/cancel", headers=hs).status_code == 409


def test_reschedule_by_student_needs_confirmation(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    a, b = _slot(client, hm, 2), _slot(client, hm, 3)
    sess = client.post("/api/sessions", headers=hs, json={"slot_id": a}).get_json()["id"]
    client.post(f"/api/sessions/{sess}/confirm", headers=hm)
    r = client.post(f"/api/sessions/{sess}/reschedule", headers=hs, json={"slot_id": b})
    assert r.status_code == 200 and r.get_json()["status"] == "pending" and r.get_json()["slot_id"] == b
    assert any("moved the session" in m for m in _messages(client, hm))
    assert client.post("/api/sessions", headers=hs, json={"slot_id": a}).status_code == 201  # old slot was freed
    assert client.post(f"/api/sessions/{sess}/reschedule", headers=hm, json={"slot_id": a}).status_code == 409  # now taken


def test_session_privacy(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    sess = client.post("/api/sessions", headers=hs, json={"slot_id": _slot(client, hm)}).get_json()["id"]
    _, outsider = make.student()
    h = login_as(client, outsider)
    assert client.get(f"/api/sessions/{sess}", headers=h).status_code == 404
    assert client.post(f"/api/sessions/{sess}/cancel", headers=h).status_code == 404
    assert client.get("/api/sessions", headers=h).get_json() == []
    assert client.get("/api/sessions?status=nonsense", headers=hs).status_code == 400


def test_log_past_session_and_future_dates_rejected(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    sid = _past_session(client, hs, msid)
    assert client.get(f"/api/sessions/{sid}", headers=hm).get_json()["status"] == "completed"
    start, _ = future(1)
    r = client.post("/api/sessions/log", headers=hs, json={"mentoring_id": msid, "start_time": start, "notes": "Future session notes"})
    assert r.status_code == 400 and "future" in r.get_json()["error"]["message"]  # US-12 AC 3
    assert client.post("/api/sessions/log", headers=hs, json={"mentoring_id": msid, "start_time": start, "notes": "short"}).status_code == 400


def test_notes_only_after_start(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    sess = client.post("/api/sessions", headers=hs, json={"slot_id": _slot(client, hm)}).get_json()["id"]
    client.post(f"/api/sessions/{sess}/confirm", headers=hm)
    assert client.put(f"/api/sessions/{sess}/notes", headers=hm, json={"notes": "We discussed the plan in detail."}).status_code == 409


def test_scheduler_completes_finished_sessions(app, client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    sess = client.post("/api/sessions", headers=hs, json={"slot_id": _slot(client, hm)}).get_json()["id"]
    client.post(f"/api/sessions/{sess}/confirm", headers=hm)
    with app.app_context():
        s = db.session.get(MentoringSession, sess)
        s.start_time, s.end_time = utcnow() - timedelta(hours=2), utcnow() - timedelta(hours=1)
        db.session.commit()
    out = app.test_cli_runner().invoke(args=["run-jobs"]).output
    assert "'completed_sessions': 1" in out
    r = client.put(f"/api/sessions/{sess}/notes", headers=hm, json={"notes": "We discussed the plan in detail."})
    assert r.status_code == 200 and r.get_json()["notes"].startswith("We discussed")


def test_ending_mentorship_cancels_future_sessions_and_frees_slots(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    slot = _slot(client, hm)
    sess = client.post("/api/sessions", headers=hs, json={"slot_id": slot}).get_json()["id"]
    client.post(f"/api/mentoring/{msid}/end", headers=hs)
    client.post(f"/api/mentoring/{msid}/end", headers=hm)
    assert client.get(f"/api/sessions/{sess}", headers=hs).get_json()["status"] == "cancelled"
    assert client.get("/api/availability", headers=hm).get_json()[0]["status"] == "available"


# ---------------- C10 Action items ----------------

def test_action_items_assign_toggle_delete(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    sess = _past_session(client, hs, msid)
    r = client.post(f"/api/sessions/{sess}/actions", headers=hm, json={"item": "Finish statistics module", "assigned_to": "student"})
    assert r.status_code == 201 and r.get_json()["assigned_to"] == "student" and r.get_json()["created_by"] == "mentor"
    item = r.get_json()["id"]
    assert any("New action item" in m for m in _messages(client, hs))
    assert client.patch(f"/api/actions/{item}/status", headers=hm, json={"done": True}).status_code == 403  # not the assignee
    assert client.patch(f"/api/actions/{item}/status", headers=hs, json={"done": True}).get_json()["done"] is True
    assert client.delete(f"/api/actions/{item}", headers=hs).status_code == 403  # not the creator
    assert len(client.get("/api/actions", headers=hs).get_json()) == 1
    assert client.delete(f"/api/actions/{item}", headers=hm).status_code == 200
    assert client.get(f"/api/sessions/{sess}/actions", headers=hs).get_json() == []


def test_action_item_rules(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    upcoming = client.post("/api/sessions", headers=hs, json={"slot_id": _slot(client, hm)}).get_json()["id"]
    assert client.post(f"/api/sessions/{upcoming}/actions", headers=hs, json={"item": "Read book", "assigned_to": "student"}).status_code == 409
    done = _past_session(client, hs, msid)
    assert client.post(f"/api/sessions/{done}/actions", headers=hs, json={"item": "Read book", "assigned_to": "coordinator"}).status_code == 400
    assert client.post(f"/api/sessions/{done}/actions", headers=hs, json={"item": "ab", "assigned_to": "student"}).status_code == 400
    _, outsider = make.student()
    assert client.post(f"/api/sessions/{done}/actions", headers=login_as(client, outsider),
                       json={"item": "Read book", "assigned_to": "student"}).status_code == 404


# ---------------- C11 Feedback ----------------

SCORES = {"communication": 5, "helpfulness": 4, "preparedness": 5, "comments": "Very clear guidance."}


def test_session_feedback_once_per_session_and_anonymous_to_receiver(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    sess = _past_session(client, hs, msid)
    r = client.post(f"/api/sessions/{sess}/feedback", headers=hs, json=SCORES)
    assert r.status_code == 201 and r.get_json()["rating"] == 5 and r.get_json()["given_by_me"] is True
    assert client.post(f"/api/sessions/{sess}/feedback", headers=hs, json=SCORES).status_code == 409
    received = client.get("/api/feedback/mine", headers=hm).get_json()["received"]
    assert received[0]["giver_id"] is None and received[0]["comments"] == "Very clear guidance."
    assert client.post(f"/api/sessions/{sess}/feedback", headers=hm, json=SCORES).status_code == 201  # mentor may give too


def test_feedback_validation_and_session_state(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    upcoming = client.post("/api/sessions", headers=hs, json={"slot_id": _slot(client, hm)}).get_json()["id"]
    assert client.post(f"/api/sessions/{upcoming}/feedback", headers=hs, json=SCORES).status_code == 409
    done = _past_session(client, hs, msid)
    assert client.post(f"/api/sessions/{done}/feedback", headers=hs, json={**SCORES, "helpfulness": 6}).status_code == 400
    assert client.post(f"/api/sessions/{done}/feedback", headers=hs, json={**SCORES, "comments": "x" * 501}).status_code == 400
    _, outsider = make.student()
    assert client.post(f"/api/sessions/{done}/feedback", headers=login_as(client, outsider), json=SCORES).status_code == 404


def test_final_feedback_public_only_for_students(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    assert client.post(f"/api/mentoring/{msid}/feedback", headers=hm, json={**SCORES, "is_public": True}).status_code == 400
    r = client.post(f"/api/mentoring/{msid}/feedback", headers=hs, json={**SCORES, "is_public": True})
    assert r.status_code == 201 and r.get_json()["kind"] == "final"
    assert client.post(f"/api/mentoring/{msid}/feedback", headers=hs, json=SCORES).status_code == 409
    _, viewer = make.student()
    public = client.get(f"/api/mentors/{mid}/feedback", headers=login_as(client, viewer)).get_json()
    assert len(public) == 1 and public[0]["giver_id"] is None


def test_feedback_edit_window(app, client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    fid = client.post(f"/api/sessions/{_past_session(client, hs, msid)}/feedback", headers=hs, json=SCORES).get_json()["id"]
    r = client.put(f"/api/feedback/{fid}", headers=hs, json={**SCORES, "communication": 3})
    assert r.status_code == 200 and r.get_json()["scores"]["communication"] == 3
    assert client.put(f"/api/feedback/{fid}", headers=hm, json=SCORES).status_code == 404  # not the author
    with app.app_context():
        db.session.get(Feedback, fid).created_on = utcnow() - timedelta(minutes=16)
        db.session.commit()
    assert client.put(f"/api/feedback/{fid}", headers=hs, json=SCORES).status_code == 409


def test_staff_read_feedback_anonymously_and_platform_feedback(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    client.post(f"/api/sessions/{_past_session(client, hs, msid)}/feedback", headers=hs, json=SCORES)
    _, aemail = make.staff("admin")
    ha = login_as(client, aemail)
    staff = client.get("/api/admin/feedback", headers=ha).get_json()
    assert staff and staff[0]["giver_id"] is None and staff[0]["receiver_id"] is None and staff[0]["mentoring_id"] is None
    assert client.get("/api/admin/feedback", headers=hs).status_code == 403
    r = client.post("/api/platform-feedback", headers=hs, json={"comments": "Reminders before expiry would help.", "rating": 4})
    assert r.status_code == 201 and "user" not in str(r.get_json())
    assert client.post("/api/platform-feedback", headers=hs, json={"comments": "short"}).status_code == 400
    assert len(client.get("/api/platform-feedback", headers=ha).get_json()) == 1
    assert client.get("/api/platform-feedback", headers=hs).status_code == 403

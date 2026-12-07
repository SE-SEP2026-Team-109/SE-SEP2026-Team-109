"""Sprint 2: C7 Goals (US-10) and C8 Availability (US-16)."""

from datetime import date, timedelta

from tests.conftest import future, login_as, matched_pair

TOMORROW = (date.today() + timedelta(days=1)).isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()


# ---------------- C7 Goals ----------------

def test_student_creates_edits_and_deletes_own_goal(client, make):
    _, semail = make.student()
    h = login_as(client, semail)
    r = client.post("/api/goals", headers=h, json={"title": "Finish SQL course", "deadline": TOMORROW, "tags": ["SQL", " SQL "]})
    assert r.status_code == 201
    g = r.get_json()
    assert g["status"] == "todo" and g["visibility"] == "private" and g["tags"] == ["SQL"]
    r = client.put(f"/api/goals/{g['id']}", headers=h, json={"title": "Finish the SQL course", "visibility": "mentors"})
    assert r.status_code == 200 and r.get_json()["visibility"] == "mentors"
    assert client.patch(f"/api/goals/{g['id']}/status", headers=h, json={"status": "in_progress"}).get_json()["status"] == "in_progress"
    assert client.patch(f"/api/goals/{g['id']}/status", headers=h, json={"status": "finished"}).status_code == 400
    assert client.delete(f"/api/goals/{g['id']}", headers=h).status_code == 200
    assert client.get("/api/goals", headers=h).get_json() == []  # soft-deleted goals disappear
    assert client.put(f"/api/goals/{g['id']}", headers=h, json={"title": "Again"}).status_code == 404


def test_goal_target_date_cannot_be_in_the_past(client, make):
    _, semail = make.student()
    h = login_as(client, semail)
    assert client.post("/api/goals", headers=h, json={"title": "Old goal", "deadline": YESTERDAY}).status_code == 400
    assert client.post("/api/goals", headers=h, json={"title": "Today", "deadline": date.today().isoformat()}).status_code == 201
    gid = client.get("/api/goals", headers=h).get_json()[0]["id"]
    assert client.put(f"/api/goals/{gid}", headers=h, json={"deadline": YESTERDAY}).status_code == 400


def test_goal_validation_and_roles(client, make):
    _, semail = make.student()
    _, memail = make.mentor()
    h = login_as(client, semail)
    assert client.post("/api/goals", headers=h, json={"title": "ab", "deadline": TOMORROW}).status_code == 400
    assert client.post("/api/goals", headers=h, json={"title": "Valid", "deadline": TOMORROW, "visibility": "everyone"}).status_code == 400
    assert client.post("/api/goals", headers=login_as(client, memail), json={"title": "Mentor goal", "deadline": TOMORROW}).status_code == 403
    assert client.post("/api/goals", json={"title": "No token", "deadline": TOMORROW}).status_code == 401


def test_only_owner_can_change_goal(client, make):
    _, e1 = make.student()
    _, e2 = make.student()
    gid = client.post("/api/goals", headers=login_as(client, e1), json={"title": "Mine", "deadline": TOMORROW}).get_json()["id"]
    other = login_as(client, e2)
    assert client.put(f"/api/goals/{gid}", headers=other, json={"title": "Hacked"}).status_code == 404
    assert client.patch(f"/api/goals/{gid}/status", headers=other, json={"status": "done"}).status_code == 404
    assert client.delete(f"/api/goals/{gid}", headers=other).status_code == 404


def test_mentorship_only_needs_active_mentorship(client, make):
    _, semail = make.student()
    h = login_as(client, semail)
    r = client.post("/api/goals", headers=h, json={"title": "Private plan", "deadline": TOMORROW, "visibility": "mentorship_only"})
    assert r.status_code == 409


def test_mentor_reads_goals_read_only_and_privacy(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    for title, vis in [("Private", "private"), ("For mentors", "mentors"), ("Only my mentor", "mentorship_only")]:
        client.post("/api/goals", headers=hs, json={"title": title, "deadline": TOMORROW, "visibility": vis})
    seen = {g["title"] for g in client.get(f"/api/students/{sid}/goals", headers=hm).get_json()}
    assert seen == {"For mentors", "Only my mentor"}
    _, other_mentor = make.mentor()
    seen_other = {g["title"] for g in client.get(f"/api/students/{sid}/goals", headers=login_as(client, other_mentor)).get_json()}
    assert seen_other == {"For mentors"}
    gid = client.get("/api/goals", headers=hs).get_json()[0]["id"]
    assert client.put(f"/api/goals/{gid}", headers=hm, json={"title": "Mentor edit"}).status_code == 403  # read-only for mentors
    _, cemail = make.staff("coordinator")
    seen_coord = {g["title"] for g in client.get(f"/api/students/{sid}/goals", headers=login_as(client, cemail)).get_json()}
    assert seen_coord == {"For mentors", "Only my mentor"}  # coordinators: everything except private
    assert client.get(f"/api/students/{sid}/goals", headers=hs).status_code == 403


def test_open_goals_are_anonymous(client, make):
    _, semail = make.student()
    _, memail = make.mentor()
    client.post("/api/goals", headers=login_as(client, semail), json={"title": "Open goal", "deadline": TOMORROW, "visibility": "mentors"})
    goals = client.get("/api/goals/open", headers=login_as(client, memail)).get_json()
    assert goals and goals[0]["student_id"] is None and goals[0]["student_alias"].startswith("Student #")
    assert client.get("/api/goals/open", headers=login_as(client, semail)).status_code == 403


def test_goal_of_ended_mentorship_is_read_only(client, make):
    hs, hm, msid, _, _ = matched_pair(client, make)
    gid = client.post("/api/goals", headers=hs, json={"title": "Linked goal", "deadline": TOMORROW}).get_json()["id"]
    client.post(f"/api/mentoring/{msid}/end", headers=hs)
    client.post(f"/api/mentoring/{msid}/end", headers=hm)
    assert client.patch(f"/api/goals/{gid}/status", headers=hs, json={"status": "done"}).status_code == 409


# ---------------- C8 Availability ----------------

def test_mentor_adds_updates_and_removes_slots(client, make):
    _, memail = make.mentor()
    h = login_as(client, memail)
    s, e = future(2)
    r = client.post("/api/availability", headers=h, json={"start_time": s, "end_time": e})
    assert r.status_code == 201 and r.get_json()["status"] == "available"
    sid = r.get_json()["id"]
    s2, e2 = future(3)
    assert client.put(f"/api/availability/{sid}", headers=h, json={"start_time": s2, "end_time": e2}).status_code == 200
    assert len(client.get("/api/availability", headers=h).get_json()) == 1
    assert client.delete(f"/api/availability/{sid}", headers=h).status_code == 200
    assert client.get("/api/availability", headers=h).get_json() == []


def test_slot_rules_past_overlap_and_order(client, make):
    _, memail = make.mentor()
    h = login_as(client, memail)
    past_s, past_e = future(-1)
    assert client.post("/api/availability", headers=h, json={"start_time": past_s, "end_time": past_e}).status_code == 409
    s, e = future(2)
    assert client.post("/api/availability", headers=h, json={"start_time": e, "end_time": s}).status_code == 400  # end before start
    assert client.post("/api/availability", headers=h, json={"start_time": s, "end_time": e}).status_code == 201
    overlap_s, overlap_e = future(2, hour_offset=0, hours=2)
    r = client.post("/api/availability", headers=h, json={"start_time": overlap_s, "end_time": overlap_e})
    assert r.status_code == 409 and "overlaps" in r.get_json()["error"]["message"]
    long_s, long_e = future(5, hours=9)
    assert client.post("/api/availability", headers=h, json={"start_time": long_s, "end_time": long_e}).status_code == 400


def test_only_mentors_manage_slots_and_ownership(client, make):
    _, m1 = make.mentor()
    _, m2 = make.mentor()
    _, st = make.student()
    s, e = future(2)
    slot = client.post("/api/availability", headers=login_as(client, m1), json={"start_time": s, "end_time": e}).get_json()["id"]
    assert client.post("/api/availability", headers=login_as(client, st), json={"start_time": s, "end_time": e}).status_code == 403
    assert client.delete(f"/api/availability/{slot}", headers=login_as(client, m2)).status_code == 404


def test_students_see_slots_only_of_their_own_mentor(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    s, e = future(2)
    client.post("/api/availability", headers=hm, json={"start_time": s, "end_time": e})
    assert len(client.get(f"/api/mentors/{mid}/availability", headers=hs).get_json()) == 1
    _, other = make.student()
    assert client.get(f"/api/mentors/{mid}/availability", headers=login_as(client, other)).status_code == 403
    assert client.get("/api/mentors/99999/availability", headers=hs).status_code == 404


def test_booked_slot_cannot_be_changed_or_removed(client, make):
    hs, hm, msid, sid, mid = matched_pair(client, make)
    s, e = future(2)
    slot = client.post("/api/availability", headers=hm, json={"start_time": s, "end_time": e}).get_json()["id"]
    client.post("/api/sessions", headers=hs, json={"slot_id": slot})
    assert client.delete(f"/api/availability/{slot}", headers=hm).status_code == 409
    s2, e2 = future(4)
    assert client.put(f"/api/availability/{slot}", headers=hm, json={"start_time": s2, "end_time": e2}).status_code == 409
    listed = client.get("/api/availability", headers=hm).get_json()[0]
    assert listed["booking"] == "pending" and listed["status"] == "in_a_session"

"""Deadlines and withdrawal.
- Forms accepted only in the periods of the academic calendar (submission windows).
- The office answers within 5 working days (7 for some forms); while it waits for the
  student, the student answers within 5 working days; `flask deadlines` reminds once.
- The student can withdraw an open request.
- Staff and administrators see no student sections.
"""
from datetime import date

import pytest

from uniflow import deadlines
from uniflow.deadlines import (add_working_days, due_info, is_working_day, window_state, working_days_between)
from uniflow.extensions import db
from uniflow.knowledge import processing_days_of, seed_knowledge
from uniflow.knowledge_data import FORMS
from uniflow.models import Notification, Request, RequestStatus, User
from uniflow.notifications import StatusChangeError, change_status, find_request, send_deadline_reminders

from uniflow.cli import seed_departments

from .test_us16_reply_and_offices import make_staff, submit

MONDAY = date(2026, 12, 7)
BY_CODE = {f["code"]: f for f in FORMS}


@pytest.fixture
def knowledge(app):
    with app.app_context():
        seed_departments()
        seed_knowledge()


@pytest.fixture
def frozen(monkeypatch):
    """Freeze "today"; returns a setter to move it."""
    def move(day):
        monkeypatch.setattr(deadlines, "FIXED_TODAY", day)
    move(MONDAY)
    return move


# ---------------------------------------------------------------------------
# Working days and windows (offline)
# ---------------------------------------------------------------------------
def test_working_days_skip_weekends_and_holidays():
    assert add_working_days(MONDAY, 5) == date(2026, 12, 14)
    # 16 December (Independence Day) is a day off
    assert not is_working_day(date(2026, 12, 16))
    assert add_working_days(MONDAY, 7) == date(2026, 12, 17)
    # a holiday on a Sunday moves to Monday: 30.08.2026 -> 31.08.2026
    assert not is_working_day(date(2026, 8, 31))
    assert working_days_between(date(2026, 12, 4), date(2026, 12, 7)) == 1


def test_due_info_tells_overdue_and_soon():
    assert due_info(date(2026, 12, 8), MONDAY)["soon"] is True
    over = due_info(date(2026, 12, 3), MONDAY)
    assert over["overdue"] and "Overdue by 2 working days" in over["text"]
    assert due_info(None) is None


def test_window_state_open_upcoming_closed():
    windows = BY_CODE["COURSE-WITHDRAW"]["windows"]
    assert window_state(windows, date(2026, 12, 9))["state"] == "open"
    assert window_state(windows, date(2026, 12, 9))["closing_soon"] is True        # closes 11.12
    assert window_state(windows, date(2026, 12, 20))["state"] == "upcoming"
    assert window_state(windows, date(2027, 6, 1))["state"] == "closed"
    assert window_state([], MONDAY) is None


def test_every_window_is_a_valid_period():
    for form in FORMS:
        for w in form.get("windows") or []:
            assert date.fromisoformat(w["opens"]) <= date.fromisoformat(w["closes"]), form["code"]


def test_dean_and_exchange_forms_get_seven_working_days():
    assert processing_days_of("ACAD-LEAVE") == 7 and processing_days_of("INT-EXCHANGE") == 7
    assert processing_days_of("CERT-STUDY") == 5


# ---------------------------------------------------------------------------
# Processing deadline and reply deadline
# ---------------------------------------------------------------------------
def staff_set(app, req_id, status, note=None):
    with app.app_context():
        change_status(find_request(req_id), status, note)
        db.session.commit()


def test_request_gets_the_office_deadline(app, auth_client, knowledge, frozen):
    req = submit(auth_client)
    assert req["due"]["date"] == "2026-12-14" and req["due"]["days_left"] == 5
    assert req["reply_by"] is None and req["can_withdraw"] is True


def test_the_office_clock_stops_while_it_waits_for_the_student(app, auth_client, knowledge, frozen):
    req = submit(auth_client)
    staff_set(app, req["id"], "needs_info", "Write where the certificate will be presented.")
    body = auth_client.get(f"/api/requests/{req['id']}").get_json()
    assert body["due"] is None and body["reply_by"]["date"] == "2026-12-14"
    frozen(date(2026, 12, 9))
    resp = auth_client.post(f"/api/requests/{req['id']}/reply", data={"message": "For the bank."},
                            content_type="multipart/form-data")
    assert resp.status_code == 200
    body = resp.get_json()["request"]
    assert body["reply_by"] is None and body["due"]["date"] == "2026-12-14"   # 3 working days after the answer


def test_finished_request_has_no_deadline(app, auth_client, knowledge, frozen):
    req = submit(auth_client)
    staff_set(app, req["id"], "approved", "Pick it up on Friday.")
    body = auth_client.get(f"/api/requests/{req['id']}").get_json()
    assert body["due"] is None and body["can_withdraw"] is False


def test_reminders_are_sent_once(app, auth_client, knowledge, frozen):
    waiting = submit(auth_client)
    late = submit(auth_client)
    staff_set(app, waiting["id"], "needs_info", "Write where the certificate will be presented.")
    desk = make_staff(app, "desk@uniflow.edu", "DESK")   # receives office reminders
    with app.app_context():
        frozen(date(2026, 12, 11))   # one working day before reply_by (14.12)
        assert send_deadline_reminders() == {"student_reminders": 1, "office_overdue": 0, "no_answer": 0}
        assert send_deadline_reminders()["student_reminders"] == 0
        frozen(date(2026, 12, 15))   # reply_by passed, the other request is overdue (due 14.12)
        assert send_deadline_reminders() == {"student_reminders": 0, "office_overdue": 1, "no_answer": 1}
        assert send_deadline_reminders() == {"student_reminders": 0, "office_overdue": 0, "no_answer": 0}
        db.session.commit()
        desk_id = User.query.filter_by(email="desk@uniflow.edu").one().id
        kinds = {n.kind for n in Notification.query.filter_by(user_id=desk_id)}
        assert {"office_overdue", "office_no_answer"} <= kinds
    assert late["number"].encode() in desk.get("/staff/requests?view=overdue").data
    assert waiting["number"].encode() not in desk.get("/staff/requests?view=overdue").data


def test_deadlines_command(app, auth_client, knowledge, frozen):
    submit(auth_client)
    frozen(date(2026, 12, 20))
    result = app.test_cli_runner().invoke(args=["deadlines"])
    assert result.exit_code == 0 and "1 overdue" in result.output


# ---------------------------------------------------------------------------
# Submission windows
# ---------------------------------------------------------------------------
def test_form_outside_its_window_is_not_accepted(app, auth_client, knowledge, frozen):
    frozen(date(2026, 12, 20))   # between fall late withdrawal and spring withdrawal
    resp = auth_client.get("/api/requests/requirements?form=COURSE-WITHDRAW")
    assert resp.status_code == 409 and "Not open yet" in resp.get_json()["error"]
    forms = {f["code"]: f for f in auth_client.get("/api/forms").get_json()["forms"]}
    assert forms["COURSE-WITHDRAW"]["submit_url"] is None
    assert forms["COURSE-WITHDRAW"]["window"]["state"] == "upcoming"


def test_form_inside_its_window_is_accepted_with_a_warning(app, auth_client, knowledge, frozen):
    frozen(date(2026, 12, 9))
    body = auth_client.get("/api/requests/requirements?form=COURSE-WITHDRAW").get_json()
    assert body["form"]["window"]["closing_soon"] is True
    req = submit(auth_client, "COURSE-WITHDRAW")
    assert req["department"] == "Registrar's Office"


# ---------------------------------------------------------------------------
# Withdrawal
# ---------------------------------------------------------------------------
def test_student_withdraws_an_open_request(app, auth_client, knowledge, frozen):
    req = submit(auth_client)
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    resp = auth_client.post(f"/api/requests/{req['id']}/withdraw", json={"reason": "Submitted by mistake"})
    assert resp.status_code == 200
    body = resp.get_json()["request"]
    assert body["status"] == "withdrawn" and body["due"] is None and not body["can_withdraw"]
    assert body["history"][-1]["note"] == "Submitted by mistake"
    with app.app_context():
        assert Notification.query.filter_by(kind="office_withdrawn").count() == 1
    assert auth_client.post(f"/api/requests/{req['id']}/withdraw", json={}).status_code == 409
    page = f"/staff/requests/{req['id']}"
    html = desk.get(page).data
    assert b"Withdrawn" in html and b"Update status" not in html


def test_only_the_student_withdraws(app, auth_client, knowledge, frozen):
    req = submit(auth_client)
    with app.app_context():
        with pytest.raises(StatusChangeError, match="Only the student"):
            change_status(find_request(req["id"]), "withdrawn")
        db.session.rollback()
    other = app.test_client()
    from .helpers import register
    register(other, email="other@stu.uniflow.edu")
    assert other.post(f"/api/requests/{req['id']}/withdraw", json={}).status_code == 404
    with app.app_context():
        assert db.session.get(Request, find_request(req["id"]).id).status == RequestStatus.submitted


# ---------------------------------------------------------------------------
# Staff workspace
# ---------------------------------------------------------------------------
def test_staff_see_no_student_sections(app, knowledge):
    staff = make_staff(app, "desk@uniflow.edu", "DESK")
    html = staff.get("/staff/requests").data
    assert b"Incoming requests" in html and b"My checklist" not in html and b"My requests" not in html
    for page in ("/app", "/checklist", "/requests", "/requests/new", "/history", "/welcome"):
        resp = staff.get(page)
        assert resp.status_code == 302 and resp.headers["Location"].endswith("/staff/requests"), page
    # staff have their own profile page (account, office, capabilities), not the student one
    profile = staff.get("/profile")
    assert profile.status_code == 200 and b"My profile" in profile.data and b"Academic information" not in profile.data


def test_staff_request_page_shows_deadline_and_form_check(app, auth_client, knowledge, frozen):
    req = submit(auth_client)
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    html = desk.get(f"/staff/requests/{req['id']}").data.decode()
    assert "Deadline" in html and "14.12.2026" in html
    assert "Form check" in html and "Every required line" in html
    assert "Ask for information" in html and "Reject" in html

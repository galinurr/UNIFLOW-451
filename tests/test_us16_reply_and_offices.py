"""US16 closing the loop + staff offices.

1. The office returns a request ("needs information"); the student answers it
   in UniFlow (message and/or files); the request goes back to review and the
   office is notified.
2. Staff belong to an office and see only its requests. The Advising Desk
   (office DESK) sees everything and forwards a request to any office; other
   offices can only send a request back to the Advising Desk. Staff without an
   office see nothing. A dean's office sees only the students of its faculty.
"""
import io

import pytest
from werkzeug.security import generate_password_hash

from uniflow.cli import seed_departments
from uniflow.extensions import db
from uniflow.knowledge import seed_knowledge
from uniflow.models import Department, Notification, Request, RequestStatus, RequestStatusChange, User, UserRole
from uniflow.verification import now_utc

from .factories import make_pdf
from .filled_forms import filled_form
from .helpers import ENS, LSS, register, set_faculty


@pytest.fixture
def knowledge(app):
    with app.app_context():
        seed_departments()
        seed_knowledge()


def make_staff(app, email, office=None, role=UserRole.staff):
    with app.app_context():
        dep = Department.query.filter_by(code=office).one() if office else None
        db.session.add(User(full_name=email.split("@")[0], email=email, role=role,
                            department_id=dep.id if dep else None,
                            password_hash=generate_password_hash("staff-pass-123"),
                            email_verified_at=now_utc(), onboarded_at=now_utc()))
        db.session.commit()
    c = app.test_client()
    assert c.post("/api/login", json={"email": email, "password": "staff-pass-123"}).status_code == 200
    return c


def submit(client, code="CERT-STUDY"):
    data = {"form_code": code, "file:form": (io.BytesIO(filled_form(code)), "form.docx")}
    resp = client.post("/api/requests", data=data, content_type="multipart/form-data")
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["request"]


def token(client, url):
    assert client.get(url).status_code == 200
    with client.session_transaction() as session:
        return session["workflow_token"]


def ask_for_info(staff, req_id, note="Attach a clearer copy of your ID"):
    page = f"/staff/requests/{req_id}"
    resp = staff.post(page, data={"token": token(staff, page), "status": "needs_info", "note": note})
    assert resp.status_code == 302


def office_of(app, req_id):
    with app.app_context():
        return db.session.get(Request, req_id).department.code


# ---------------------------------------------------------------------------
# 1. Answering "needs information"
# ---------------------------------------------------------------------------
def test_student_answers_and_request_goes_back_to_review(app, auth_client, knowledge):
    req = submit(auth_client)
    officer = make_staff(app, "officer@uniflow.edu", office_of(app, req["id"]))
    ask_for_info(officer, req["id"])

    detail = auth_client.get(f"/api/requests/{req['id']}").get_json()
    assert detail["can_reply"] and detail["office_request"] == "Attach a clearer copy of your ID"

    resp = auth_client.post(f"/api/requests/{req['id']}/reply", content_type="multipart/form-data", data={
        "message": "Here is a new scan",
        "file:extra": (io.BytesIO(make_pdf(["ID card copy"])), "id.pdf"),
    })
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()["request"]
    assert body["status"] == "in_review" and not body["can_reply"]
    assert any(f["label"] == "Additional document (reply)" for f in body["files"])
    assert body["history"][-1]["event"] == "reply"
    assert "Here is a new scan" in body["history"][-1]["note"]

    with app.app_context():
        officer_id = User.query.filter_by(email="officer@uniflow.edu").one().id
        note = Notification.query.filter_by(user_id=officer_id, kind="office_reply").one()
        assert "Attach a clearer copy" in note.body
    listed = officer.get("/api/notifications").get_json()["notifications"]
    assert listed[0]["url"] == f"/staff/requests/{req['id']}"
    # the staff page shows the answer and the new file
    page = officer.get(f"/staff/requests/{req['id']}").data
    assert b"Student answered" in page and b"id.pdf" in page


def test_reply_only_when_office_asked(app, auth_client, knowledge):
    req = submit(auth_client)
    resp = auth_client.post(f"/api/requests/{req['id']}/reply", data={"message": "hello"},
                            content_type="multipart/form-data")
    assert resp.status_code == 409


def test_reply_needs_message_or_file_and_owner(app, auth_client, knowledge):
    req = submit(auth_client)
    ask_for_info(make_staff(app, "desk@uniflow.edu", "DESK"), req["id"])
    url = f"/api/requests/{req['id']}/reply"
    assert auth_client.post(url, data={}, content_type="multipart/form-data").status_code == 400
    other = app.test_client()
    register(other, email="other@stu.uniflow.edu")
    assert other.post(url, data={"message": "x"}, content_type="multipart/form-data").status_code == 404
    with app.app_context():
        assert db.session.get(Request, req["id"]).status == RequestStatus.needs_info


def test_corrected_form_is_checked_again(app, auth_client, knowledge):
    req = submit(auth_client)
    ask_for_info(make_staff(app, "desk@uniflow.edu", "DESK"), req["id"], "The purpose line is empty")
    bad = filled_form("CERT-STUDY", blank=("Full name",))
    resp = auth_client.post(f"/api/requests/{req['id']}/reply", content_type="multipart/form-data",
                            data={"file:form": (io.BytesIO(bad), "form.docx")})
    assert resp.status_code == 422 and resp.get_json()["issues"]
    good = filled_form("CERT-STUDY")
    resp = auth_client.post(f"/api/requests/{req['id']}/reply", content_type="multipart/form-data",
                            data={"file:form": (io.BytesIO(good), "form.docx")})
    assert resp.status_code == 200
    labels = [f["label"] for f in resp.get_json()["request"]["files"]]
    assert labels.count("Corrected form (reply)") == 1 and "Completed and signed form" in labels


# ---------------------------------------------------------------------------
# 2. Staff offices
# ---------------------------------------------------------------------------
def test_office_staff_see_only_their_office(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")
    own = office_of(app, req["id"])
    assert own == "REG"
    mine = make_staff(app, "mine@uniflow.edu", own)
    other = make_staff(app, "other@uniflow.edu", "IT")

    assert req["number"].encode() in mine.get("/staff/requests").data
    assert req["number"].encode() not in other.get("/staff/requests").data
    # a filter in the URL does not widen the view
    assert req["number"].encode() not in other.get(f"/staff/requests?department={own}").data
    assert other.get(f"/staff/requests/{req['id']}").status_code == 404
    assert other.get(req["files"][0]["download_url"]).status_code == 404
    resp = other.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "approved"})
    assert resp.status_code == 404
    assert mine.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "in_review"}).status_code == 200


def test_staff_without_office_see_nothing(app, auth_client, knowledge):
    req = submit(auth_client)
    nobody = make_staff(app, "new@uniflow.edu")
    page = nobody.get("/staff/requests").data
    assert req["number"].encode() not in page and b"not assigned to an office" in page
    assert nobody.get(f"/staff/requests/{req['id']}").status_code == 404
    assert nobody.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "approved"}).status_code == 404


def test_advising_desk_sees_everything(app, auth_client, knowledge):
    reqs = [submit(auth_client, code) for code in ("TRANSCRIPT", "RETAKE", "CERT-STUDY")]
    page = make_staff(app, "desk@uniflow.edu", "DESK").get("/staff/requests").data
    assert all(r["number"].encode() in page for r in reqs)


def test_dean_office_sees_only_its_faculty(app, auth_client, knowledge):
    set_faculty(auth_client, ENS)
    req = submit(auth_client, "LEAVE-RETURN")
    assert office_of(app, req["id"]) == "DEAN-ENS"
    ens = make_staff(app, "ens@uniflow.edu", "DEAN-ENS")
    lss = make_staff(app, "lss@uniflow.edu", "DEAN-LSS")
    assert req["number"].encode() in ens.get("/staff/requests").data
    assert req["number"].encode() not in lss.get("/staff/requests").data
    assert lss.get(f"/staff/requests/{req['id']}").status_code == 404


def test_request_keeps_the_faculty_it_was_submitted_with(app, auth_client, knowledge):
    set_faculty(auth_client, ENS)
    req = submit(auth_client, "LEAVE-RETURN")
    set_faculty(auth_client, LSS)
    assert office_of(app, req["id"]) == "DEAN-ENS"
    with app.app_context():
        assert db.session.get(Request, req["id"]).faculty == ENS


def test_advising_desk_forwards_to_the_right_office(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")
    target = "DEAN-ENS"
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    dean = make_staff(app, "dean@uniflow.edu", target)
    assert req["number"].encode() not in dean.get("/staff/requests").data

    page = f"/staff/requests/{req['id']}"
    resp = desk.post(page, data={"token": token(desk, page), "action": "forward", "department": target,
                                 "note": "Belongs to your office"})
    assert resp.status_code == 302
    assert office_of(app, req["id"]) == target
    assert req["number"].encode() in dean.get("/staff/requests").data

    detail = auth_client.get(f"/api/requests/{req['id']}").get_json()
    assert detail["status"] == "submitted"            # forwarding does not change the status
    assert detail["history"][-1]["event"] == "forwarded"
    with app.app_context():
        dean_id = User.query.filter_by(email="dean@uniflow.edu").one().id
        assert Notification.query.filter_by(user_id=dean_id, kind="office_forwarded").count() == 1
        assert RequestStatusChange.query.filter_by(event="forwarded").count() == 1


def test_office_can_only_return_a_request_to_the_advising_desk(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")
    mine = make_staff(app, "mine@uniflow.edu", "REG")
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    page = f"/staff/requests/{req['id']}"
    html = mine.get(page).data
    assert b"Return to the Advising Desk" in html and b'value="FIN"' not in html
    # another office is refused, the request stays
    mine.post(page, data={"token": token(mine, page), "action": "forward", "department": "FIN"})
    assert office_of(app, req["id"]) == "REG"
    # back to the Advising Desk: allowed, and the office loses access
    resp = mine.post(page, data={"token": token(mine, page), "action": "forward", "department": "DESK",
                                 "note": "This is a certificate, not a transcript"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/staff/requests")
    assert office_of(app, req["id"]) == "DESK"
    assert mine.get(page).status_code == 404
    with app.app_context():
        desk_id = User.query.filter_by(email="desk@uniflow.edu").one().id
        assert Notification.query.filter_by(user_id=desk_id, kind="office_forwarded").count() == 1


def test_finished_request_cannot_be_forwarded(app, auth_client, knowledge):
    req = submit(auth_client)
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    assert desk.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "approved"}).status_code == 200
    page = f"/staff/requests/{req['id']}"
    desk.post(page, data={"token": token(desk, page), "action": "forward", "department": "IT"})
    assert office_of(app, req["id"]) != "IT"


def test_admin_assigns_staff_to_office(app, knowledge):
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    make_staff(app, "new@uniflow.edu")
    with app.app_context():
        staff_id = User.query.filter_by(email="new@uniflow.edu").one().id
    t = token(admin, "/admin/staff")
    assert admin.post(f"/admin/staff/{staff_id}/department", data={"token": t, "department": "REG"}).status_code == 302
    with app.app_context():
        assert db.session.get(User, staff_id).department.code == "REG"
    resp = admin.post("/admin/staff/new", data={"token": t, "full_name": "Housing", "email": "dorm@uniflow.edu",
                                                "password": "long-password", "department": "DORM"})
    assert resp.status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="dorm@uniflow.edu").one().department.code == "DORM"


def test_staff_office_cli(app, knowledge):
    make_staff(app, "cli@uniflow.edu")
    runner = app.test_cli_runner()
    assert runner.invoke(args=["staff-office", "cli@uniflow.edu", "FIN"]).exit_code == 0
    with app.app_context():
        assert User.query.filter_by(email="cli@uniflow.edu").one().department.code == "FIN"
    assert runner.invoke(args=["staff-office", "cli@uniflow.edu", "desk"]).exit_code == 0
    with app.app_context():
        assert User.query.filter_by(email="cli@uniflow.edu").one().department.code == "DESK"
    assert runner.invoke(args=["staff-office", "cli@uniflow.edu", "none"]).exit_code == 0
    with app.app_context():
        assert User.query.filter_by(email="cli@uniflow.edu").one().department_id is None
    assert runner.invoke(args=["staff-office", "cli@uniflow.edu", "NOPE"]).exit_code != 0

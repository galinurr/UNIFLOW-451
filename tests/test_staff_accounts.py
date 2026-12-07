"""Staff and admin accounts: profile, password, deactivation, the Advising Desk's limits,
handling a request inside an office, student lookup, admin team and student tools,
demo mail suppression (migration 0015)."""
from werkzeug.security import check_password_hash

from uniflow.extensions import db
from uniflow.mailer import is_suppressed
from uniflow.models import Notification, Request, User, UserRole

from .helpers import register
from .test_us16_reply_and_offices import knowledge, make_staff, office_of, submit, token  # noqa: F401

ENS = "Faculty of Engineering and Natural Sciences"


def user(app, email):
    with app.app_context():
        return User.query.filter_by(email=email).one()


def assigned_to(app, req_id):
    with app.app_context():
        req = db.session.get(Request, req_id)
        return req.assignee.email if req.assignee else None


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
def test_staff_profile_shows_office_and_capabilities(app, knowledge):
    staff = make_staff(app, "reg@uniflow.edu", "REG")
    html = staff.get("/profile").data.decode()
    assert "My profile" in html and "Registrar&#39;s Office" in html and "What you can do" in html
    assert "Take a request" in html and "Limits of the desk" not in html
    desk = make_staff(app, "desk@uniflow.edu", "DESK").get("/profile").data.decode()
    assert "Limits of the desk" in desk and "Look up a student" in desk
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin).get("/profile").data.decode()
    assert "System overview" in admin and "Manage the team" in admin


def test_staff_edits_details_and_changes_password(app, knowledge):
    staff = make_staff(app, "reg@uniflow.edu", "REG")
    t = token(staff, "/profile")
    resp = staff.post("/profile/details", data={"token": t, "full_name": "Aliya Registrar",
                                                "job_title": "Registrar officer", "phone": "+7 727 307 95 65"})
    assert resp.status_code == 302
    person = user(app, "reg@uniflow.edu")
    assert (person.full_name, person.job_title) == ("Aliya Registrar", "Registrar officer")

    bad = staff.post("/profile/password", data={"token": t, "current_password": "wrong", "new_password": "new-pass-123",
                                               "confirm_password": "new-pass-123"})
    assert bad.status_code == 302
    assert check_password_hash(user(app, "reg@uniflow.edu").password_hash, "staff-pass-123")
    staff.post("/profile/password", data={"token": t, "current_password": "staff-pass-123",
                                          "new_password": "new-pass-123", "confirm_password": "new-pass-123"})
    assert check_password_hash(user(app, "reg@uniflow.edu").password_hash, "new-pass-123")
    # no CSRF token -> refused
    assert staff.post("/profile/details", data={"full_name": "X Y"}).status_code == 400


def test_staff_profile_api_has_no_student_fields(app, knowledge):
    staff = make_staff(app, "reg@uniflow.edu", "REG")
    assert staff.patch("/api/profile", json={"faculty": ENS}).status_code == 400
    assert staff.patch("/api/profile", json={"full_name": "New Name", "phone": "+7 701 123 45 67"}).status_code == 200


def test_password_set_by_admin_must_be_changed(app, knowledge):
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    t = token(admin, "/admin/staff")
    admin.post("/admin/staff/new", data={"token": t, "full_name": "New Officer", "email": "new@uniflow.edu",
                                         "password": "initial-pass", "department": "REG"})
    assert user(app, "new@uniflow.edu").must_change_password
    c = app.test_client()
    login = c.post("/api/login", json={"email": "new@uniflow.edu", "password": "initial-pass"})
    assert login.status_code == 200 and login.get_json()["must_change_password"] is True
    resp = c.get("/staff/requests")
    assert resp.status_code == 302 and "/profile?must=password" in resp.headers["Location"]
    assert b"Choose your own password" in c.get("/profile?must=password").data
    t = token(c, "/profile")
    c.post("/profile/password", data={"token": t, "current_password": "initial-pass",
                                      "new_password": "my-own-pass", "confirm_password": "my-own-pass"})
    assert not user(app, "new@uniflow.edu").must_change_password
    assert c.get("/staff/requests").status_code == 200


# ---------------------------------------------------------------------------
# Deactivation
# ---------------------------------------------------------------------------
def test_deactivated_staff_cannot_work(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    reg = make_staff(app, "reg@uniflow.edu", "REG")
    page = f"/staff/requests/{req['id']}"
    reg.post(page, data={"token": token(reg, page), "action": "take"})
    assert assigned_to(app, req["id"]) == "reg@uniflow.edu"

    staff_id = user(app, "reg@uniflow.edu").id
    t = token(admin, "/admin/staff")
    assert admin.post(f"/admin/staff/{staff_id}/active", data={"token": t, "active": "0"}).status_code == 302
    assert not user(app, "reg@uniflow.edu").is_active
    assert assigned_to(app, req["id"]) is None                     # back to the office queue
    assert reg.get("/staff/requests").status_code == 302           # the open session ends
    resp = app.test_client().post("/api/login", json={"email": "reg@uniflow.edu", "password": "staff-pass-123"})
    assert resp.status_code == 403 and "deactivated" in resp.get_json()["error"]

    admin.post(f"/admin/staff/{staff_id}/active", data={"token": t, "active": "1"})
    assert user(app, "reg@uniflow.edu").is_active


def test_admin_cannot_deactivate_self_or_last_admin(app, knowledge):
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    me = user(app, "boss@uniflow.edu").id
    t = token(admin, "/admin/staff")
    admin.post(f"/admin/staff/{me}/active", data={"token": t, "active": "0"})
    assert user(app, "boss@uniflow.edu").is_active
    admin.post("/admin/staff/new", data={"token": t, "full_name": "Second Admin", "email": "admin2@uniflow.edu",
                                         "password": "initial-pass", "role": "admin"})
    second = user(app, "admin2@uniflow.edu")
    assert second.role == UserRole.admin and second.department_id is None
    admin.post(f"/admin/staff/{second.id}/active", data={"token": t, "active": "0"})
    assert not user(app, "admin2@uniflow.edu").is_active


def test_admin_resets_staff_password(app, knowledge):
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    make_staff(app, "reg@uniflow.edu", "REG")
    staff_id = user(app, "reg@uniflow.edu").id
    t = token(admin, "/admin/staff")
    admin.post(f"/admin/staff/{staff_id}/password", data={"token": t, "password": "temporary-1"})
    person = user(app, "reg@uniflow.edu")
    assert check_password_hash(person.password_hash, "temporary-1") and person.must_change_password


# ---------------------------------------------------------------------------
# The Advising Desk: sees everything, decides only on its own requests
# ---------------------------------------------------------------------------
def test_desk_is_read_only_for_a_staffed_office(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")                 # -> Registrar's Office
    reg = make_staff(app, "reg@uniflow.edu", "REG")
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    page = f"/staff/requests/{req['id']}"

    html = desk.get(page).data.decode()
    assert "Read-only for the Advising Desk" in html and "Update status" not in html
    assert "Remind the office" in html and "Forward to another office" in html
    assert req["files"][0]["download_url"] not in html
    assert desk.get(req["files"][0]["download_url"]).status_code == 404
    resp = desk.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "approved"})
    assert resp.status_code == 403
    t = token(desk, page)
    desk.post(page, data={"token": t, "status": "approved"})
    desk.post(page, data={"token": t, "action": "take"})
    with app.app_context():
        r = db.session.get(Request, req["id"])
        assert r.status.value == "submitted" and r.assigned_to_id is None

    # the office itself decides
    assert reg.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "in_review"}).status_code == 200


def test_desk_reminds_the_office_once_a_day(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")
    make_staff(app, "reg@uniflow.edu", "REG")
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    page = f"/staff/requests/{req['id']}"
    t = token(desk, page)
    assert desk.post(page, data={"token": t, "action": "remind", "note": "The student came today"}).status_code == 302
    desk.post(page, data={"token": t, "action": "remind"})
    with app.app_context():
        reg_id = User.query.filter_by(email="reg@uniflow.edu").one().id
        notes = Notification.query.filter_by(user_id=reg_id, kind="office_nudge").all()
        assert len(notes) == 1 and "The student came today" in notes[0].body
    # the office cannot "remind" itself
    reg = make_staff(app, "reg2@uniflow.edu", "REG")
    assert reg.post(page, data={"token": token(reg, page), "action": "remind"}).status_code == 403


def test_desk_covers_an_office_with_nobody_in_uniflow(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    html = desk.get(f"/staff/requests/{req['id']}").data.decode()
    assert "Read-only" not in html and "covers its requests" in html
    assert desk.get(req["files"][0]["download_url"]).status_code == 200
    assert desk.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "in_review"}).status_code == 200


# ---------------------------------------------------------------------------
# Handling a request inside an office
# ---------------------------------------------------------------------------
def test_take_release_and_automatic_handler(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")
    first = make_staff(app, "first@uniflow.edu", "REG")
    second = make_staff(app, "second@uniflow.edu", "REG")
    page = f"/staff/requests/{req['id']}"

    first.post(page, data={"token": token(first, page), "action": "take"})
    assert assigned_to(app, req["id"]) == "first@uniflow.edu"
    assert req["number"].encode() in first.get("/staff/requests?view=mine").data
    assert req["number"].encode() not in second.get("/staff/requests?view=mine").data
    # only the handler gives it back
    second.post(page, data={"token": token(second, page), "action": "release"})
    assert assigned_to(app, req["id"]) == "first@uniflow.edu"
    first.post(page, data={"token": token(first, page), "action": "release"})
    assert assigned_to(app, req["id"]) is None

    # whoever decides first handles it
    assert second.patch(f"/api/staff/requests/{req['id']}/status", json={"status": "in_review"}).status_code == 200
    assert assigned_to(app, req["id"]) == "second@uniflow.edu"
    # forwarded: the new office decides who handles it
    second.post(page, data={"token": token(second, page), "action": "forward", "department": "DESK"})
    assert office_of(app, req["id"]) == "DESK" and assigned_to(app, req["id"]) is None


# ---------------------------------------------------------------------------
# Student lookup (Advising Desk and admins)
# ---------------------------------------------------------------------------
def test_student_lookup_for_the_desk_only(app, auth_client, knowledge):
    auth_client.patch("/api/profile", json={"faculty": ENS, "phone": "+7 701 555 44 33", "student_id": "220103099"})
    req = submit(auth_client)
    desk = make_staff(app, "desk@uniflow.edu", "DESK")
    listing = desk.get("/staff/students?q=220103099").data.decode()
    assert "Test Student" in listing
    student_id = user(app, "student@stu.uniflow.edu").id
    card = desk.get(f"/staff/students/{student_id}").data.decode()
    assert req["number"] in card and ENS in card and "555 44 33" not in card
    assert make_staff(app, "reg@uniflow.edu", "REG").get("/staff/students").status_code == 403
    assert auth_client.get("/staff/students").status_code == 403


# ---------------------------------------------------------------------------
# Admin: students and applicants
# ---------------------------------------------------------------------------
def test_admin_creates_student_with_faculty_and_program(app, knowledge):
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    url = "/admin/students/new"
    t = token(admin, url)
    data = {"token": t, "full_name": "Dana Admin-Made", "email": "dana@stu.uniflow.edu", "password": "initial-pass",
            "faculty": ENS, "program": "Computer Science", "student_id": "250103777", "year_of_study": "2"}
    assert admin.post(url, data={**data, "faculty": ""}).status_code == 200      # faculty is required
    with app.app_context():
        assert User.query.filter_by(email="dana@stu.uniflow.edu").first() is None
    assert admin.post(url, data={**data, "email": "dana@gmail.com"}).status_code == 200   # university email only
    assert admin.post(url, data=data).status_code == 302
    dana = user(app, "dana@stu.uniflow.edu")
    assert (dana.faculty, dana.program, dana.student_id, dana.year_of_study) == (ENS, "Computer Science",
                                                                                 "250103777", 2)
    assert dana.must_change_password and dana.is_verified


def test_admin_manages_and_enrols_applicants(app, client, knowledge):
    register(client, email="future@gmail.com", role="applicant", full_name="Future Student")
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    assert b"Future Student" in admin.get("/admin/students?role=applicant").data
    assert b"Future Student" not in admin.get("/admin/students").data
    person_id = user(app, "future@gmail.com").id
    page = f"/admin/students/{person_id}"
    assert admin.get(page).status_code == 200
    t = token(admin, page)
    admin.post(f"{page}/enrol", data={"token": t, "email": "future@stu.uniflow.edu", "student_id": "260103500",
                                      "faculty": ENS, "program": "Computer Science", "year_of_study": "1"})
    enrolled = user(app, "future@stu.uniflow.edu")
    assert enrolled.id == person_id and enrolled.role == UserRole.student and enrolled.faculty == ENS
    with app.app_context():
        assert Notification.query.filter_by(user_id=person_id, kind="account_enrolled").count() == 1


def test_admin_edits_student_profile_and_resets_password(app, auth_client, knowledge):
    admin = make_staff(app, "boss@uniflow.edu", role=UserRole.admin)
    student_id = user(app, "student@stu.uniflow.edu").id
    page = f"/admin/students/{student_id}"
    t = token(admin, page)
    admin.post(f"{page}/profile", data={"token": t, "full_name": "Test Student", "email": "student@stu.uniflow.edu",
                                        "faculty": ENS, "program": "Mathematics", "year_of_study": "3"})
    assert user(app, "student@stu.uniflow.edu").program == "Mathematics"
    admin.post(f"{page}/profile", data={"token": t, "full_name": "Test Student", "email": "student@gmail.com"})
    assert user(app, "student@stu.uniflow.edu").program == "Mathematics"      # refused: not a university email
    admin.post(f"{page}/password", data={"token": t, "password": "temporary-1"})
    assert user(app, "student@stu.uniflow.edu").must_change_password
    resp = auth_client.get("/dashboard")
    assert resp.status_code == 302 and "/profile?must=password" in resp.headers["Location"]


# ---------------------------------------------------------------------------
# Demo mail never leaves the server
# ---------------------------------------------------------------------------
def test_demo_domains_are_suppressed():
    domains = ("example.com", "uniflow.edu")
    assert is_suppressed("aruzhan.bekova@uniflow.edu", domains)
    assert is_suppressed("registrar@uniflow.edu", domains)
    assert is_suppressed("aigerim.nurlanova@example.com", domains)
    assert not is_suppressed("real.person@gmail.com", domains)
    assert not is_suppressed("someone@notexample.com", domains)

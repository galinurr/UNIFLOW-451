"""`flask seed` keeps the default routing rules in step with knowledge_data.py without touching
the rules an administrator edited; conflicting rules (e.g. a test rule "rule000" left from a demo)
are shown on the Workflows page and by `flask routing-check`; `flask staff-office` moves a person
to another office and gives their open requests back to the old office's queue (migration 0016)."""
from uniflow.extensions import db
from uniflow.knowledge import routing_conflicts, seed_routing_rules
from uniflow.models import Department, Request, RoutingRule, User, UserRole

from .test_us16_reply_and_offices import knowledge, make_staff, submit, token  # noqa: F401


def rule(name):
    return RoutingRule.query.filter_by(name=name).one()


def test_seed_updates_unedited_default_rules_and_keeps_edited_ones(app, knowledge):
    with app.app_context():
        it, reg = (Department.query.filter_by(code=c).one() for c in ("IT", "REG"))
        transcript, cert = rule("Form: TRANSCRIPT"), rule("Form: CERT-STUDY")
        assert transcript.is_default and not transcript.customized
        transcript.department_id, transcript.priority = it.id, 7          # out of date, never edited
        cert.department_id, cert.customized = it.id, True                # saved by an administrator
        db.session.commit()

        counts = seed_routing_rules()
        db.session.commit()
        assert counts["updated"] >= 1 and counts["kept"] >= 1
        assert rule("Form: TRANSCRIPT").department_id == reg.id and rule("Form: TRANSCRIPT").priority == 50
        assert rule("Form: CERT-STUDY").department_id == it.id

        again = seed_routing_rules()                                      # nothing left to do
        db.session.commit()
        assert again["added"] == again["updated"] == again["retired"] == 0


def test_seed_switches_off_a_default_rule_removed_from_the_data(app, knowledge):
    with app.app_context():
        reg = Department.query.filter_by(code="REG").one()
        db.session.add(RoutingRule(name="Form: OLD-FORM", priority=50, form_code="OLD-FORM", department_id=reg.id,
                                   is_active=True, is_default=True))
        db.session.commit()
        assert seed_routing_rules()["retired"] == 1
        db.session.commit()
        assert not rule("Form: OLD-FORM").is_active


def test_a_test_rule_that_hijacks_a_form_is_reported_and_can_be_switched_off(app, knowledge):
    with app.app_context():
        it = Department.query.filter_by(code="IT").one()
        db.session.add(RoutingRule(name="rule000", priority=0, form_code="TRANSCRIPT", department_id=it.id,
                                   is_active=True))
        db.session.commit()
        found = routing_conflicts()
        assert [(c["rule"].name, c["form"].code, c["kind"]) for c in found] == [("rule000", "TRANSCRIPT", "overrides")]

    result = app.test_cli_runner().invoke(args=["routing-check", "--deactivate"])
    assert result.exit_code == 0 and "rule000" in result.output
    with app.app_context():
        assert not rule("rule000").is_active and routing_conflicts() == []


def test_workflows_page_shows_conflicts_and_resets_an_edited_rule(app, knowledge):
    admin = make_staff(app, "admin@uniflow.edu", role=UserRole.admin)
    with app.app_context():
        it = Department.query.filter_by(code="IT").one()
        db.session.add(RoutingRule(name="rule000", priority=0, form_code="TRANSCRIPT", department_id=it.id,
                                   is_active=True))
        edited = rule("Form: TRANSCRIPT")
        edited.priority, edited.customized = 60, True
        db.session.commit()
        own_id, test_id = edited.id, rule("rule000").id
    html = admin.get("/admin/workflows").data.decode()
    assert "Check these rules" in html and "rule000" in html and "Reset to default" in html

    t = token(admin, "/admin/workflows")
    assert admin.post(f"/admin/workflows/{test_id}/active", data={"token": t}).status_code == 302
    assert admin.post(f"/admin/workflows/{own_id}/reset", data={"token": t}).status_code == 302
    with app.app_context():
        assert not db.session.get(RoutingRule, test_id).is_active
        reset = db.session.get(RoutingRule, own_id)
        assert reset.priority == 50 and not reset.customized


def test_staff_office_cli_moves_the_person_and_releases_their_requests(app, auth_client, knowledge):
    req = submit(auth_client, "TRANSCRIPT")                     # -> Registrar's Office
    reg = make_staff(app, "reg@uniflow.edu", "REG")
    page = f"/staff/requests/{req['id']}"
    reg.post(page, data={"token": token(reg, page), "action": "take"})
    with app.app_context():
        assert db.session.get(Request, req["id"]).assignee.email == "reg@uniflow.edu"

    runner = app.test_cli_runner()
    result = runner.invoke(args=["staff-office", "reg@uniflow.edu", "IT"])
    assert result.exit_code == 0, result.output
    assert "IT Services" in result.output and "1 open request" in result.output
    with app.app_context():
        person = User.query.filter_by(email="reg@uniflow.edu").one()
        moved = db.session.get(Request, req["id"])
        assert person.department.code == "IT"
        assert moved.assigned_to_id is None and moved.department.code == "REG"   # the request stays with the office

    assert runner.invoke(args=["staff-office", "reg@uniflow.edu", "none"]).exit_code == 0
    with app.app_context():
        assert User.query.filter_by(email="reg@uniflow.edu").one().department_id is None
    assert runner.invoke(args=["staff-office", "reg@uniflow.edu", "NOPE"]).exit_code != 0
    assert runner.invoke(args=["staff-office", "student@stu.uniflow.edu", "IT"]).exit_code != 0

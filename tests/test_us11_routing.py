"""US11 Automatically Route Request.

As a student or applicant, I want my submitted request to be automatically
directed to the appropriate university department so that it can be
processed by the responsible department.
Precondition: the user has filled in the request form and is ready to submit.
"""
import io

import pytest

from ai.routing import dean_for_faculty, keyword_hits, route
from uniflow.cli import DEPARTMENTS, seed_departments
from uniflow.extensions import db
from uniflow.knowledge import routing_rule_data, seed_knowledge
from uniflow.knowledge_data import DEFAULT_ROUTE, FORMS, STUDENT_DEAN
from uniflow.models import Request, RoutingRule

from .filled_forms import filled_form
from .helpers import set_faculty

GENERAL = {"code": "GENERAL", "category": "general", "department": None}
RULES = [dict(r, id=i, active=True) for i, r in enumerate(routing_rule_data(), 1)]


# ---------------------------------------------------------------------------
# Router (offline)
# ---------------------------------------------------------------------------
DEANS = {"DEAN-ENS": "Faculty of Engineering and Natural Sciences", "DEAN-BS": "Business School",
         "DEAN-LSS": "Faculty of Law and Social Sciences", "DEAN-EH": "Faculty of Education and Humanities"}


def test_every_form_has_a_route():
    for f in FORMS:
        spec = {"code": f["code"], "category": f["category"], "department": f["department"]}
        decision = route(spec, "", RULES, DEFAULT_ROUTE, student_dean="DEAN-ENS")
        expected = {None: DEFAULT_ROUTE, STUDENT_DEAN: "DEAN-ENS"}.get(f["department"], f["department"])
        assert decision["department"] == expected, f["code"]


def test_dean_form_goes_to_the_dean_office_of_the_students_faculty():
    spec = {"code": "ACAD-LEAVE", "category": "academic", "department": STUDENT_DEAN}
    for dean in DEANS:
        decision = route(spec, "", RULES, DEFAULT_ROUTE, student_dean=dean)
        assert decision["department"] == dean and decision["confidence"] == "high"
        assert decision["reason"] == "the dean's office of your faculty"


def test_dean_form_without_faculty_goes_to_the_advising_desk():
    spec = {"code": "TRANSFER", "category": "academic", "department": STUDENT_DEAN}
    decision = route(spec, "", RULES, DEFAULT_ROUTE, student_dean=None)
    assert decision["department"] == "DESK" and decision["confidence"] == "low"
    assert "faculty is not filled in" in decision["reason"]


@pytest.mark.parametrize("faculty, dean", [
    ("Faculty of Engineering and Natural Sciences", "DEAN-ENS"),
    ("faculty of law and social sciences", "DEAN-LSS"),
    ("Business School", "DEAN-BS"),
    ("Education and Humanities", "DEAN-EH"),
    ("", None), (None, None), ("Faculty of Medicine", None),
])
def test_faculty_is_matched_to_its_dean_office(faculty, dean):
    assert dean_for_faculty(faculty, DEANS) == dean


@pytest.mark.parametrize("text, department", [
    ("I would like a room in the dormitory", "DORM"),
    ("Прошу предоставить место в общежитии", "DORM"),
    ("Жатақханадан орын беруіңізді сұраймын", "DORM"),
    ("Please refund my tuition payment", "FIN"),
    ("Прошу перенести экзамен по математике", "ACAD"),
    ("I need a deferment from the army", "MIL"),
    ("I forgot the password of my portal account", "IT"),
    ("Прошу выдать транскрипт", "REG"),
    ("В системе неправильная оценка по физике", "REG"),
    ("Нужна справка с места учебы", "DESK"),
    ("Хочу оформить академический отпуск", "DEAN-ENS"),
    ("Please explain the weather tomorrow", DEFAULT_ROUTE),
])
def test_general_application_is_routed_by_content(text, department):
    assert route(GENERAL, text, RULES, DEFAULT_ROUTE, student_dean="DEAN-ENS")["department"] == department


@pytest.mark.parametrize("text, department", [
    ("Need a bed in student lodging", "DORM"),       # no keyword, but "lodging" means housing
    ("Хочу сменить специальность на IT", "DEAN-ENS"),  # "сменить специальность" ~ transfer
    ("Ретейк по матану", "ACAD"),                     # "ретейк" ~ retake
])
def test_words_of_the_same_meaning_route_too(text, department):
    decision = route(GENERAL, text, RULES, DEFAULT_ROUTE, student_dean="DEAN-ENS")
    assert decision["department"] == department, decision


def test_words_of_several_offices_go_to_the_advising_desk():
    decision = route(GENERAL, "dormitory and tuition payment", RULES, DEFAULT_ROUTE,
                     names={"DORM": "Student Housing", "FIN": "Finance and Accounting", "DESK": "Advising Desk"})
    assert decision["department"] == "DESK" and decision["rule"] is None and decision["confidence"] == "low"
    assert decision["reason"] == ("the request is about several offices (Student Housing, Finance and Accounting): "
                                  "the Advising Desk will send it to the right one")


def test_confidence_grows_with_the_number_of_matched_words():
    one = route(GENERAL, "I need a dormitory", RULES, DEFAULT_ROUTE)
    two = route(GENERAL, "I need a room in the dormitory", RULES, DEFAULT_ROUTE)
    assert one["confidence"] == "low" and two["confidence"] == "medium"
    assert two["reason"].startswith("the request mentions:")


def test_inactive_rule_is_skipped():
    rules = [dict(r, active=False) if r["name"] == "General: housing" else r for r in RULES]
    assert route(GENERAL, "dormitory", rules, DEFAULT_ROUTE)["department"] == DEFAULT_ROUTE


def test_category_rule_is_the_fallback_for_a_form_without_office():
    spec = {"code": "NEW-FORM", "category": "finance", "department": None}
    decision = route(spec, "", RULES, DEFAULT_ROUTE)
    assert decision["department"] == "FIN" and "finance" in decision["reason"]
    assert decision["confidence"] == "medium"


def test_no_rule_means_the_advising_desk():
    decision = route({"code": "X", "category": "unknown"}, "", RULES, DEFAULT_ROUTE,
                     names={"DESK": "Advising Desk"})
    assert decision == {"department": "DESK", "rule": None, "matched": [], "confidence": "low",
                        "reason": "no rule matched: the Advising Desk will send it to the right office"}



@pytest.mark.parametrize("text", ["Добрый день, у меня вопрос", "просто хочу уточнить", "нужна помощь",
                                  "Сәлеметсіз бе, сұрағым бар", "Hello, just a question"])
def test_greetings_and_filler_words_go_to_the_advising_desk(text):
    """"день" is not "деньги", "просто" is not "просрочка": such words route nowhere."""
    assert route(GENERAL, text, RULES, DEFAULT_ROUTE)["department"] == "DESK"


def test_greeting_does_not_hide_the_real_topic():
    assert route(GENERAL, "Добрый день! Хочу пересдать экзамен", RULES, DEFAULT_ROUTE)["department"] == "ACAD"
    assert route(GENERAL, "нужна материальная помощь", RULES, DEFAULT_ROUTE)["department"] == "FIN"

def test_keywords_match_word_endings_and_phrases():
    assert keyword_hits("общежитии", ["общежитие"]) == ["общежитие"]
    assert keyword_hits("my student id card", ["student id"]) == ["student id"]
    assert keyword_hits("studentid", ["student id"]) == []


def test_rule_data_is_consistent():
    names = [r["name"] for r in routing_rule_data()]
    assert len(names) == len(set(names))
    offices = {code for code, _name, _faculty in DEPARTMENTS}
    assert {r["department"] for r in routing_rule_data()} <= offices | {STUDENT_DEAN}
    assert DEFAULT_ROUTE == "DESK" and DEFAULT_ROUTE in offices


# ---------------------------------------------------------------------------
# API (PostgreSQL)
# ---------------------------------------------------------------------------
@pytest.fixture
def knowledge(app):
    with app.app_context():
        seed_departments()
        seed_knowledge()


def submit_general(client, request_text, comment=None):
    data = {"form_code": "GENERAL",
            "file:form": (io.BytesIO(filled_form("GENERAL", values={"Request text": request_text})), "app.docx")}
    if comment:
        data["comment"] = comment
    return client.post("/api/requests", data=data, content_type="multipart/form-data")


def test_seed_creates_rules(app, knowledge):
    with app.app_context():
        assert RoutingRule.query.count() == len(routing_rule_data())
        seed_knowledge()                                   # idempotent
        assert RoutingRule.query.count() == len(routing_rule_data())


def test_scenario_request_routed_to_responsible_office(auth_client, knowledge):
    resp = submit_general(auth_client, "Прошу предоставить место в общежитии на весенний семестр")
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["request"]["department"] == "Student Housing"
    assert body["request"]["routing"]["rule"] == "General: housing"
    assert "Student Housing (the request mentions: общежитие)" in body["message"]


def test_comment_is_used_for_routing_too(auth_client, knowledge):
    body = submit_general(auth_client, "Please help me", comment="It is about my tuition contract").get_json()
    assert body["request"]["department"] == "Finance and Accounting"


def test_unclear_request_goes_to_the_advising_desk(auth_client, knowledge):
    body = submit_general(auth_client, "Hello, I have a question").get_json()
    assert body["request"]["department"] == "Advising Desk"
    assert body["request"]["routing"]["reason"] == ("no rule matched: the Advising Desk will send it "
                                                    "to the right office")
    assert body["request"]["routing"]["confidence"] == "low"


def test_request_about_several_offices_goes_to_the_advising_desk(auth_client, knowledge):
    body = submit_general(auth_client, "I need a room in the dormitory and a refund of my tuition").get_json()
    assert body["request"]["department"] == "Advising Desk"
    assert "several offices" in body["request"]["routing"]["reason"]


def test_study_process_goes_to_the_dean_office_of_the_student(auth_client, knowledge):
    set_faculty(auth_client, "Business School")
    body = submit_general(auth_client, "Прошу оформить академический отпуск").get_json()
    assert body["request"]["department"] == "Dean's Office — Business School"
    assert body["request"]["routing"]["rule"] == "General: study process"


def test_specific_form_goes_to_its_office(auth_client, knowledge):
    data = {"form_code": "TUITION-INSTALL",
            "file:form": (io.BytesIO(filled_form("TUITION-INSTALL")), "install.docx")}
    body = auth_client.post("/api/requests", data=data, content_type="multipart/form-data").get_json()
    assert body["request"]["department"] == "Finance and Accounting"
    assert body["request"]["routing"]["reason"] == "the office responsible for this form"


def test_changed_rule_changes_routing(app, auth_client, knowledge):
    with app.app_context():
        rule = RoutingRule.query.filter_by(name="General: housing").one()
        rule.is_active = False
        db.session.commit()
    body = submit_general(auth_client, "I need a room in the dormitory").get_json()
    assert body["request"]["department"] == "Advising Desk"


def test_routing_is_saved_with_the_request(app, auth_client, knowledge):
    submit_general(auth_client, "Please move my exam to another day")
    with app.app_context():
        req = Request.query.one()
        assert req.department.code == "ACAD" and req.routing_rule.name == "General: exams"
        assert req.routing_reason.startswith("the request mentions:") and req.routing_confidence == "low"


def test_check_shows_where_the_request_will_go(auth_client, knowledge):
    data = {"form_code": "GENERAL",
            "file:form": (io.BytesIO(filled_form("GENERAL", values={"Request text": "refund of payment"})),
                          "app.docx")}
    body = auth_client.post("/api/requests/check", data=data, content_type="multipart/form-data").get_json()
    assert body["route"]["department"] == "Finance and Accounting"

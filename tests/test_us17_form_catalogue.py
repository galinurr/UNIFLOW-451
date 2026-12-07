"""Catalogue extension: 12 new forms, 4 new categories, forms submitted outside UniFlow."""
import io

import pytest

from ai import semantic
from ai.routing import route
from uniflow.cli import seed_departments
from uniflow.knowledge import routing_rule_data, seed_knowledge
from uniflow.knowledge_data import (CATEGORIES, DEFAULT_ROUTE, FORMS, REQUIRED_DOCUMENTS, ROUTING_RULES,
                                    STUDENT_DEAN, SUBMISSION_METHODS)

from .filled_forms import filled_form

NEW = ["CERT-SOCIAL", "ALUMNI-ARCHIVE", "MED-SUBMIT", "GRADE-APPEAL", "FX-REQUEST", "EXAM-SUMMER", "COURSE-REG",
       "COURSE-WITHDRAW", "INT-EXCHANGE", "INT-AGREEMENT", "INT-DOUBLE", "PERSONAL-UPDATE"]
BY_CODE = {f["code"]: f for f in FORMS}
OUTSIDE = {"MED-SUBMIT", "FX-REQUEST", "COURSE-REG", "EXAM-SUMMER"}
RULES = [dict(r, id=i, active=True) for i, r in enumerate(routing_rule_data(), 1)]
GENERAL = {"code": "GENERAL", "category": "general", "department": None}


# ---------------------------------------------------------------------------
# Data (offline)
# ---------------------------------------------------------------------------
def test_new_forms_are_in_the_catalogue_with_known_categories_and_offices():
    offices = {"DESK", "REG", "ACAD", "MIL", "IT", "ADM", "FIN", "DORM", STUDENT_DEAN}
    for code in NEW:
        form = BY_CODE[code]
        assert form["category"] in CATEGORIES, code
        assert form["department"] in offices, code
        assert form.get("submission_method", "uniflow") in SUBMISSION_METHODS, code
    assert {f["code"] for f in FORMS if f.get("submission_method", "uniflow") != "uniflow"} == OUTSIDE


def test_every_category_has_a_fallback_rule():
    covered = {r["category"] for r in ROUTING_RULES if r.get("category")}
    assert set(CATEGORIES) - {"general"} <= covered


def test_grade_appeal_goes_to_the_dean_office_of_the_student():
    spec = {"code": "GRADE-APPEAL", "category": "academic", "department": STUDENT_DEAN}
    assert route(spec, "", RULES, DEFAULT_ROUTE, student_dean="DEAN-LSS")["department"] == "DEAN-LSS"


def test_time_limited_forms_show_their_dates():
    for code in ("FX-REQUEST", "EXAM-SUMMER", "COURSE-REG", "COURSE-WITHDRAW", "GRADE-APPEAL", "MED-SUBMIT"):
        assert BY_CODE[code].get("deadline") or BY_CODE[code].get("windows"), code


def test_name_change_needs_the_new_id_and_the_proof():
    assert [d["key"] for d in REQUIRED_DOCUMENTS["PERSONAL-UPDATE"]] == ["id_copy", "name_change_proof"]


@pytest.mark.parametrize("text, office", [
    ("хочу поехать по обмену в Корею", "ACAD"),
    ("учеба за границей", "ACAD"),
    ("хочу подать апелляцию", "DEAN-ENS"),
    ("grade appeal for calculus", "DEAN-ENS"),      # the phrase wins over the word "grade" (registrar)
    ("сменила фамилию, нужно обновить данные", "REG"),
    ("хочу отказаться от дисциплины", "REG"),
    ("был больничный, пропустил занятия", "ACAD"),
    ("нужна справка в военкомат", "MIL"),           # the phrase wins over "справка" (Advising Desk)
])
def test_free_form_requests_about_the_new_topics(text, office):
    assert route(GENERAL, text, RULES, DEFAULT_ROUTE, student_dean="DEAN-ENS")["department"] == office


@pytest.fixture(scope="module")
def index():
    entries = [semantic.form_entry({**f, "category": CATEGORIES[f["category"]],
                                    "required_documents": REQUIRED_DOCUMENTS.get(f["code"], [])}) for f in FORMS]
    return semantic.Index(entries)


@pytest.mark.parametrize("query, code", [
    ("справка на соцвыплаты", "CERT-SOCIAL"),
    ("архивная справка", "ALUMNI-ARCHIVE"),
    ("I graduated, need a certificate", "ALUMNI-ARCHIVE"),
    ("больничный", "MED-SUBMIT"),
    ("апелляция", "GRADE-APPEAL"),
    ("заказать fx", "FX-REQUEST"),
    ("летний семестр", "EXAM-SUMMER"),
    ("регистрация на курсы", "COURSE-REG"),
    ("отказаться от предмета", "COURSE-WITHDRAW"),
    ("учеба за границей", "INT-EXCHANGE"),
    ("перезачет кредитов", "INT-AGREEMENT"),
    ("двойной диплом", "INT-DOUBLE"),
    ("вышла замуж сменила фамилию", "PERSONAL-UPDATE"),
    # the old forms keep their place
    ("справка", "CERT-STUDY"),
    ("бросить универ", "WITHDRAW"),
    ("мои оценки", "TRANSCRIPT"),
])
def test_search_finds_the_new_forms_without_pushing_out_the_old_ones(index, query, code):
    _info, hits = semantic.search(query, index)
    assert hits and hits[0]["entry"].item["code"] == code, (query, [h["entry"].item["code"] for h in hits[:3]])


# ---------------------------------------------------------------------------
# API: forms submitted outside UniFlow
# ---------------------------------------------------------------------------
@pytest.fixture
def knowledge(app):
    with app.app_context():
        seed_departments()
        seed_knowledge()


def forms_by_code(client):
    return {f["code"]: f for f in client.get("/api/forms").get_json()["forms"]}


def test_portal_and_external_forms_have_no_template_and_no_online_submission(auth_client, knowledge):
    forms = forms_by_code(auth_client)
    fx, med, leave = forms["FX-REQUEST"], forms["MED-SUBMIT"], forms["ACAD-LEAVE"]
    assert fx["submit_url"] is None and fx["file_url"] is None
    assert fx["submission_method"] == "university_portal" and "portal" in fx["how_to_submit"]
    assert med["submission_method"] == "external_form" and "three working days" in med["deadline"]
    assert leave["submission_method"] == "uniflow" and leave["how_to_submit"] is None and leave["submit_url"]


def test_a_portal_form_cannot_be_submitted_here(auth_client, knowledge):
    resp = auth_client.get("/api/requests/requirements?form=FX-REQUEST")
    assert resp.status_code == 409 and "portal" in resp.get_json()["error"]
    data = {"form_code": "FX-REQUEST", "file:form": (io.BytesIO(filled_form("CERT-STUDY")), "fx.docx")}
    resp = auth_client.post("/api/requests", data=data, content_type="multipart/form-data")
    assert resp.status_code == 409


def test_new_forms_submitted_here_are_routed_to_their_office(auth_client, knowledge):
    for code, office in [("PERSONAL-UPDATE", "Registrar's Office"), ("INT-EXCHANGE", "Academic Affairs")]:
        reqs = auth_client.get(f"/api/requests/requirements?form={code}").get_json()
        assert reqs["form"]["department"] == office
    assert [s["key"] for s in auth_client.get("/api/requests/requirements?form=PERSONAL-UPDATE")
            .get_json()["slots"]] == ["form", "id_copy", "name_change_proof"]


def test_search_result_tells_where_the_form_is_submitted(auth_client, knowledge):
    body = auth_client.get("/api/search", query_string={"q": "заказать fx"}).get_json()
    top = next(r for r in body["results"] if r["type"] == "form")
    assert top["code"] == "FX-REQUEST" and top["submit_url"] is None and top["how_to_submit"]

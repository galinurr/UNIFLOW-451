"""Student profile, autofilled form templates and the document checklist API."""
import io

import docx
import pytest

from ai import service as ai_service
from uniflow.cli import seed_departments
from uniflow.knowledge import seed_knowledge
from uniflow.models import UniversityForm

from .factories import make_docx
from .helpers import register, upload

PROFILE = {"student_id": "220103045", "faculty": "Faculty of Engineering and Natural Sciences",
           "program": "Computer Science", "year_of_study": 3, "phone": "+7 701 123 45 67"}


@pytest.fixture
def knowledge(app, monkeypatch):
    monkeypatch.setattr(ai_service, "get_llm_provider", lambda: None)
    with app.app_context():
        seed_departments()
        seed_knowledge()


def form_id(app, code):
    with app.app_context():
        return UniversityForm.query.filter_by(code=code).one().id


def docx_text(data):
    return "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
def test_profile_fields_are_saved(auth_client):
    resp = auth_client.patch("/api/profile", json=PROFILE)
    user = resp.get_json()["user"]
    assert resp.status_code == 200
    assert user["profile"] == PROFILE and user["profile_complete"] is True


def test_profile_starts_incomplete(auth_client):
    user = auth_client.get("/api/profile").get_json()["user"]
    assert user["profile_complete"] is False and user["profile"]["student_id"] is None


@pytest.mark.parametrize("field,value,message", [
    ("student_id", "12ab", "6 to 12 digits"),
    ("year_of_study", 9, "1 to 7"),
    ("year_of_study", "third", "1 to 7"),
    ("phone", "123", "full phone number"),
    ("faculty", "x" * 121, "at most 120"),
])
def test_profile_validation(auth_client, field, value, message):
    resp = auth_client.patch("/api/profile", json={field: value})
    assert resp.status_code == 400 and message in resp.get_json()["error"]


def test_profile_field_can_be_cleared(auth_client):
    auth_client.patch("/api/profile", json=PROFILE)
    user = auth_client.patch("/api/profile", json={"phone": ""}).get_json()["user"]
    assert user["profile"]["phone"] is None and user["profile_complete"] is False


def test_applicant_needs_only_a_phone(client):
    register(client, email="applicant@gmail.com", role="applicant")
    user = client.patch("/api/profile", json={"phone": "+7 701 000 00 00"}).get_json()["user"]
    assert user["profile_complete"] is True


def test_profile_options_list_faculties(auth_client):
    assert "Business School" in auth_client.get("/api/profile/options").get_json()["faculties"]


# ---------------------------------------------------------------------------
# Autofill (US6)
# ---------------------------------------------------------------------------
def test_template_is_filled_from_the_profile(app, auth_client, knowledge):
    auth_client.patch("/api/profile", json=PROFILE)
    resp = auth_client.get(f"/api/forms/{form_id(app, 'ACAD-LEAVE')}/file?autofill=1")
    text = docx_text(resp.data)
    assert resp.status_code == 200 and "_filled.docx" in resp.headers["Content-Disposition"]
    assert "Full name: Test Student" in text and "Student ID: 220103045" in text
    assert "Faculty / program, course (year): Faculty of Engineering and Natural Sciences / Computer Science, 3 year" in text
    assert "Reason for academic leave: ____" in text  # form-specific lines stay for the student


def test_template_without_autofill_stays_blank(app, auth_client, knowledge):
    auth_client.patch("/api/profile", json=PROFILE)
    text = docx_text(auth_client.get(f"/api/forms/{form_id(app, 'ACAD-LEAVE')}/file").data)
    assert "Student ID: ____" in text


def test_autofilled_template_passes_the_us9_check_for_profile_lines(app, auth_client, knowledge):
    auth_client.patch("/api/profile", json=PROFILE)
    data = auth_client.get(f"/api/forms/{form_id(app, 'ACAD-LEAVE')}/file?autofill=1").data
    body = auth_client.post("/api/requests/check", data={
        "form_code": "ACAD-LEAVE", "file:form": (io.BytesIO(data), "form.docx"),
    }, content_type="multipart/form-data").get_json()
    problem_fields = {i.get("field") for i in body["issues"]}
    assert not problem_fields & {"Full name", "Student ID", "Phone", "Email"}
    assert "Reason for academic leave" in problem_fields


# ---------------------------------------------------------------------------
# Checklist
# ---------------------------------------------------------------------------
def test_checklist_requires_login(client, knowledge):
    assert client.get("/api/checklist", headers={"Accept": "application/json"}).status_code == 401


def test_checklist_page_renders(auth_client, knowledge):
    assert auth_client.get("/checklist").status_code == 200


def test_goals_with_progress(auth_client, knowledge):
    body = auth_client.get("/api/checklist").get_json()
    keys = [goal["key"] for goal in body["goals"]]
    assert {"admission", "academic_leave", "dormitory"} <= set(keys)
    assert keys[0] != "admission"  # a student sees student goals first
    assert all(goal["progress"]["done"] == 0 for goal in body["goals"])


def test_applicant_sees_admission_first(client, knowledge):
    register(client, email="applicant@gmail.com", role="applicant")
    assert client.get("/api/checklist").get_json()["goals"][0]["key"] == "admission"


def test_empty_checklist_lists_what_is_missing(auth_client, knowledge):
    body = auth_client.get("/api/checklist/academic_leave").get_json()
    keys = [i["key"] for i in body["items"]]
    assert keys == ["form", "reason_proof", "id_copy"]
    assert all(i["status"] == "missing" for i in body["items"])
    assert body["progress"]["percent"] == 0 and body["ready"] is False
    assert body["items"][0]["template_url"].endswith("?autofill=1")


def test_unknown_goal(auth_client, knowledge):
    assert auth_client.get("/api/checklist/moon_trip").status_code == 404


def test_uploaded_document_is_matched(auth_client, knowledge):
    upload(auth_client, make_docx(["СПРАВКА", "Медицинская справка, форма 075/у",
                                   "Дана Test Student в том, что он находился на лечении.",
                                   "Дата выдачи: 01.12.2026"]), "medical.docx")
    body = auth_client.get("/api/checklist/academic_leave").get_json()
    item = next(i for i in body["items"] if i["key"] == "reason_proof")
    assert item["status"] in ("ok", "problem") and item["document"]["filename"] == "medical.docx"
    assert "docs=reason_proof:" in body["submit_url"]


def test_goal_is_remembered(auth_client, knowledge):
    auth_client.get("/api/checklist/dormitory")
    assert auth_client.get("/api/checklist").get_json()["current"] == "dormitory"


def test_pick_a_document_by_hand(auth_client, knowledge):
    doc_id = upload(auth_client, make_docx(["Some scan of my ID card"]), "id.docx").get_json()["id"]
    body = auth_client.put("/api/checklist/academic_leave/items/id_copy", json={"document_id": doc_id}).get_json()
    item = next(i for i in body["items"] if i["key"] == "id_copy")
    assert item["picked"] == doc_id and item["document"]["id"] == doc_id

    body = auth_client.put("/api/checklist/academic_leave/items/id_copy", json={"document_id": None}).get_json()
    assert next(i for i in body["items"] if i["key"] == "id_copy")["picked"] is None


@pytest.mark.parametrize("payload,status", [
    ({"document_id": "00000000-0000-0000-0000-000000000000"}, 404),
    ({"document_id": "not-a-uuid"}, 404),
    ({}, 400),
])
def test_pick_rejects_bad_input(auth_client, knowledge, payload, status):
    assert auth_client.put("/api/checklist/academic_leave/items/id_copy", json=payload).status_code == status


def test_cannot_pick_someone_elses_document(app, client, knowledge):
    register(client, email="other@stu.uniflow.edu")
    other_doc = upload(client, make_docx(["ID card"]), "id.docx").get_json()["id"]
    client.post("/api/logout")
    register(client)
    resp = client.put("/api/checklist/academic_leave/items/id_copy", json={"document_id": other_doc})
    assert resp.status_code == 404


def test_unknown_item(auth_client, knowledge):
    resp = auth_client.put("/api/checklist/academic_leave/items/unicorn", json={"document_id": None})
    assert resp.status_code == 404

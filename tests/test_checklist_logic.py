"""Document checklist logic (ai/checklist.py) without the database."""
from datetime import date

import pytest

from ai.checklist import build_checklist, match_score, name_tokens, names_match, parse_date

TODAY = date(2026, 12, 4)
NAME = "Myrzagali Akslu"
FORM = {"code": "ADMISSION", "title": "Application for admission",
        "labels": ["Full name", "ID number", "Phone", "Email", "Date"]}

ITEMS = [
    {"key": "form", "label": "Completed application form", "rule": {"form": FORM}},
    {"key": "id_doc", "label": "ID document",
     "rule": {"doc_types": ["id_document"], "name_check": True, "check_expiry": True}},
    {"key": "school_cert", "label": "School certificate",
     "rule": {"doc_types": ["certificate", "transcript", "other"], "name_check": True,
              "keywords": ["аттестат", "attestat", "school leaving"]}},
    {"key": "unt_cert", "label": "UNT certificate",
     "rule": {"doc_types": ["certificate", "other"], "name_check": True, "keywords": ["ент", "unt"]}},
    {"key": "photo", "label": "Photo", "rule": {"image_only": True, "keywords": ["photo", "фото"]}},
    {"key": "medical_cert", "label": "Medical certificate",
     "rule": {"doc_types": ["certificate", "other"], "keywords": ["075", "медицин"], "name_check": True,
              "max_age_days": 180}},
]

FILLED_FORM = ("APPLICATION FOR ADMISSION\nFull name: Myrzagali Akslu\nID number: 050101500123\n"
               "Phone: +7 701 123 45 67\nEmail: akslu@gmail.com\nDate: 01.12.2026 Signature: [signature]\n"
               "ADMISSION · Sample form")


def doc(id_, doc_type, text="", filename=None, status="processed", ext="pdf", **fields):
    return {"id": id_, "filename": filename or f"{id_}.{ext}", "ext": ext, "status": status,
            "error": "No readable text found." if status == "failed" else None,
            "doc_type": doc_type, "doc_type_label": doc_type, "text": text, "text_source": "file",
            "fields": fields, "uploaded_at": "2026-12-01T10:00:00"}


def full_set():
    return [
        doc("f", "application_form", FILLED_FORM),
        doc("id", "id_document", "УДОСТОВЕРЕНИЕ ЛИЧНОСТИ", ext="jpg",
            full_name="АҚСЛУ МЫРЗАҒАЛИ", expiry_date="15.06.2031"),
        doc("sc", "certificate", "АТТЕСТАТ об общем среднем образовании", full_name="Акслу Мырзагали"),
        doc("unt", "certificate", "Сертификат ЕНТ, баллы: 115", full_name="Akslu Myrzagali"),
        doc("ph", "other", "", filename="photo_3x4.jpg", ext="jpg"),
        doc("med", "certificate", "Медицинская справка форма 075/у", full_name="Мырзагали Акслу",
            issue_date="20.11.2026"),
    ]


def by_key(result):
    return {i["key"]: i for i in result["items"]}


# --- names and dates ----------------------------------------------------------
@pytest.mark.parametrize("a,b", [
    ("МЫРЗАҒАЛИ АҚСЛУ", "Myrzagali Akslu"),
    ("Сагимбаев Нурдаулет Ерланович", "Nurdaulet Sagimbayev"),
    ("Akslu Myrzagali", "Myrzagali Akslu"),
    ("Ivanov", "Ivan Ivanov"),
])
def test_same_person_in_any_script_and_order(a, b):
    assert names_match(a, b)


def test_different_people_do_not_match():
    assert not names_match("Aigerim Sadykova", "Myrzagali Akslu")


def test_label_words_are_not_names():
    assert name_tokens("ФИО: Акслу Мырзагали") == ["akslu", "myrzagali"]


def test_dates():
    assert parse_date("12.03.2025") == date(2025, 3, 12)
    assert parse_date("2025-03-01") == date(2025, 3, 1)
    assert parse_date("31.02.2025") is None and parse_date(None) is None


# --- checklist ----------------------------------------------------------------
def test_everything_in_place_is_ready():
    result = build_checklist(ITEMS, full_set(), NAME, today=TODAY)
    assert [i["status"] for i in result["items"]] == ["ok"] * 6
    assert result["progress"] == {"done": 6, "total": 6, "percent": 100} and result["ready"]


def test_school_and_unt_certificates_are_told_apart():
    items = by_key(build_checklist(ITEMS, full_set(), NAME, today=TODAY))
    assert items["school_cert"]["document"]["id"] == "sc"
    assert items["unt_cert"]["document"]["id"] == "unt"
    assert items["medical_cert"]["document"]["id"] == "med"


def test_missing_documents():
    docs = [d for d in full_set() if d["id"] not in ("sc", "unt")]
    result = build_checklist(ITEMS, docs, NAME, today=TODAY)
    items = by_key(result)
    assert items["school_cert"]["status"] == items["unt_cert"]["status"] == "missing"
    assert result["progress"]["done"] == 4 and not result["ready"]


def test_a_document_is_used_only_once():
    docs = [doc("c1", "certificate", "Аттестат и сертификат ЕНТ")]
    items = by_key(build_checklist(ITEMS, docs, NAME, today=TODAY))
    used = [i["key"] for i in items.values() if i["document"]]
    assert len(used) == 1


def test_name_of_another_person_is_a_problem():
    docs = full_set()
    docs[2]["fields"]["full_name"] = "Садыкова Айгерим"
    item = by_key(build_checklist(ITEMS, docs, NAME, today=TODAY))["school_cert"]
    assert item["status"] == "problem" and "does not match" in item["problems"][0]


def test_expired_id_is_a_problem():
    docs = full_set()
    docs[1]["fields"]["expiry_date"] = "01.01.2025"
    item = by_key(build_checklist(ITEMS, docs, NAME, today=TODAY))["id_doc"]
    assert item["status"] == "problem" and "expired on 01.01.2025" in item["problems"][0]


def test_old_medical_certificate_is_a_problem():
    docs = full_set()
    docs[5]["fields"]["issue_date"] = "01.01.2026"
    item = by_key(build_checklist(ITEMS, docs, NAME, today=TODAY))["medical_cert"]
    assert item["status"] == "problem" and "180 days" in item["problems"][0]


def test_unreadable_file_is_found_by_name_and_flagged():
    docs = [d for d in full_set() if d["id"] != "unt"] + [doc("bad", None, filename="сертификат ЕНТ.pdf",
                                                              status="failed")]
    item = by_key(build_checklist(ITEMS, docs, NAME, today=TODAY))["unt_cert"]
    assert item["status"] == "problem" and "cannot be read" in item["problems"][0]


def test_incomplete_form_is_a_problem():
    docs = full_set()
    docs[0]["text"] = FILLED_FORM.replace("+7 701 123 45 67", "________")
    item = by_key(build_checklist(ITEMS, docs, NAME, today=TODAY))["form"]
    assert item["status"] == "problem" and any("Phone" in p for p in item["problems"])


def test_missing_name_is_only_a_note():
    docs = full_set()
    del docs[3]["fields"]["full_name"]
    item = by_key(build_checklist(ITEMS, docs, NAME, today=TODAY))["unt_cert"]
    assert item["status"] == "ok" and item["notes"]


def test_hand_picked_document_wins():
    docs = full_set() + [doc("med2", "certificate", "Медицинская справка 075/у", full_name=NAME,
                             issue_date="01.12.2026")]
    items = by_key(build_checklist(ITEMS, docs, NAME, choices={"medical_cert": "med"}, today=TODAY))
    assert items["medical_cert"]["document"]["id"] == "med" and items["medical_cert"]["picked"] == "med"
    assert {c["id"] for c in items["medical_cert"]["candidates"]} == {"med", "med2"}


def test_photo_needs_an_image():
    assert match_score(ITEMS[4]["rule"], doc("p", "other", filename="photo.pdf")) == 0
    assert match_score(ITEMS[4]["rule"], doc("p", "other", filename="photo.jpg", ext="jpg")) > 0

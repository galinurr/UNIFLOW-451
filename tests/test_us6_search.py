"""US6 search logic without the database (ai/search.py on the prepared data
from uniflow/knowledge_data.py)."""
import pytest

from ai.search import has_meaningful_words, search_faq, search_forms, words_match
from uniflow.knowledge_data import FAQ, FORMS

FAQ_ITEMS = [{**e} for e in FAQ]


def top_form(query):
    found = search_forms(query, FORMS)
    return found[0][0]["code"] if found else None


def top_faq(query):
    found = search_faq(query, FAQ_ITEMS)
    return found[0][0]["code"] if found else None


# ---------------------------------------------------------------------------
# Task 1: dataset
# ---------------------------------------------------------------------------
def test_dataset_has_the_forms_catalogue_with_required_fields():
    assert 25 <= len(FORMS) <= 35   # 15 original forms + 12 of the catalogue extension
    codes = [f["code"] for f in FORMS]
    assert len(codes) == len(set(codes))
    for f in FORMS:
        assert f["title"] and f["description"] and f["category"]
        # every form has an office, except the free-form application routed by content (US11)
        assert f["department"] or f["code"] == "GENERAL"
        assert len(f["keywords"]) >= 3


def test_knowledge_base_has_10_to_15_entries_linked_to_existing_forms():
    assert 10 <= len(FAQ) <= 15
    form_codes = {f["code"] for f in FORMS}
    for e in FAQ:
        assert e["question"].endswith("?") or e["question"].endswith(".")
        assert e["answer"] and e["keywords"]
        assert set(e["forms"]) <= form_codes


# ---------------------------------------------------------------------------
# Task 2: search logic
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("query, code", [
    ("I need to take a break from my studies", "ACAD-LEAVE"),
    ("академический отпуск", "ACAD-LEAVE"),
    ("академ", "ACAD-LEAVE"),
    ("мне нужна справка с места учебы для визы", "CERT-STUDY"),
    ("official transcript with my GPA", "TRANSCRIPT"),
    ("хочу перевестись на другую специальность", "TRANSFER"),
    ("место в общежитии", "DORM"),
    ("маған жатақхана керек", "DORM"),
    ("отсрочка от армии", "MIL-CERT"),
    ("завалил экзамен, нужна пересдача", "RETAKE"),
    ("pay tuition in installments", "TUITION-INSTALL"),
    ("потерял студенческий билет", "ID-DUPLICATE"),
    ("документы для поступления, я абитуриент", "ADMISSION"),
])
def test_description_finds_the_right_form(query, code):
    assert top_form(query) == code


def test_word_endings_match_but_different_words_do_not():
    assert words_match("справку", "справка")
    assert words_match("общежития", "общежитие")
    assert not words_match("transfer", "transcript")
    assert not words_match("id", "idea")


@pytest.mark.parametrize("query", ["what is the weather in Almaty", "best pizza recipe", "qwertyuiop"])
def test_unrelated_query_finds_nothing(query):
    assert search_forms(query, FORMS) == []


def test_filler_only_query_has_no_meaningful_words():
    assert not has_meaningful_words("I need a form")
    assert not has_meaningful_words("мне нужна форма")
    assert has_meaningful_words("мне нужна справка")


def test_results_are_limited_and_sorted():
    found = search_forms("справка", FORMS, limit=3)
    assert len(found) <= 3
    scores = [info["score"] for _, info in found]
    assert scores == sorted(scores, reverse=True)

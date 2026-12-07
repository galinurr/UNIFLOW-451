"""Interface languages: English, Russian, Kazakh (l10n/, uniflow/i18n.py, uniflow/i18n_text.py).

The first group needs no database: catalogs, plural forms, formatting and the translation of
the English texts UniFlow keeps in the database (routing reasons, history notes, form check).
The second group goes through the web app: the language switcher, the browser language,
API messages and notifications written in the recipient's language."""
import datetime as dt
import json
import re

import l10n
from l10n import check as catalog_check
from l10n import force_locale, gettext as _, ngettext

PLACEHOLDER = re.compile(r"%\((\w+)\)[sd]")


# ---------------------------------------------------------------------------
# Catalogs (no database)
# ---------------------------------------------------------------------------
def test_every_interface_text_is_translated_with_the_same_placeholders():
    messages, origin = catalog_check.collect()
    assert len(messages) > 1000          # Python, templates, JavaScript and the catalogue data
    for lang in ("ru", "kk"):
        problems = catalog_check.problems(lang, messages)
        assert problems == [], [(kind, text[:60], origin.get(text)) for kind, text, _d in problems[:10]]


def test_catalogs_have_no_stale_entries():
    for lang in ("ru", "kk"):
        assert catalog_check.unused(lang) == []


def test_catalog_files_are_valid_json_without_empty_values():
    for lang in ("ru", "kk"):
        with open(f"{l10n.CATALOG_DIR}/{lang}.json", encoding="utf-8") as fh:
            data = json.load(fh)
        assert data and all(v for v in data.values())


def test_template_texts_with_a_percent_sign_are_escaped():
    """Jinja's newstyle gettext always formats with %, so a literal % must be written %%."""
    messages, origin = catalog_check.collect()
    for text in messages:
        if str(origin.get(text, "")).startswith("templates/"):
            assert "%" not in PLACEHOLDER.sub("", text).replace("%%", ""), text


def test_language_codes():
    assert l10n.normalize("ru-RU") == "ru" and l10n.normalize("kz") == "kk" and l10n.normalize("KK_kz") == "kk"
    assert l10n.normalize("de") is None and l10n.normalize("") is None and l10n.normalize(None) is None


def test_russian_and_kazakh_plural_forms():
    assert [l10n.plural_index("ru", n) for n in (1, 2, 5, 11, 21, 22, 25, 111)] == [0, 1, 2, 2, 0, 1, 2, 2]
    assert {l10n.plural_index("kk", n) for n in (1, 2, 5, 21)} == {0}
    with force_locale("ru"):
        assert ngettext("%(num)d word", "%(num)d words", 1) == "1 слово"
        assert ngettext("%(num)d word", "%(num)d words", 3) == "3 слова"
        assert ngettext("%(num)d word", "%(num)d words", 11) == "11 слов"
    with force_locale("kk"):
        assert ngettext("%(num)d word", "%(num)d words", 3) == "3 сөз"
    with force_locale("en"):
        assert ngettext("%(num)d word", "%(num)d words", 1) == "1 word"


def test_gettext_formats_and_falls_back_to_english():
    with force_locale("ru"):
        assert _("Request %(number)s was approved", number="R-1") == "Заявка R-1 одобрена"
        assert _("A text nobody translated") == "A text nobody translated"
    with force_locale("kk"):
        assert _("Log in") == "Кіру"
    assert l10n.get_locale() == "en"          # force_locale restores the language


def test_texts_stored_in_english_are_shown_in_the_reader_language():
    from uniflow.i18n_text import check_message, document_error, history_note, routing_reason
    with force_locale("ru"):
        assert routing_reason("the office responsible for this form") == "отдел, отвечающий за эту форму"
        assert routing_reason("the dean's office of your faculty", staff=True) == "деканат факультета студента"
        assert (routing_reason("no rule matched: the Advising Desk will send it to the right office")
                == "ни одно правило не подошло: Консультационный центр направит заявку в нужный отдел")
        assert routing_reason("forwarded by staff: wrong office") == "переслано сотрудником: wrong office"
        assert (history_note("Forwarded from Advising Desk to the Registrar's Office. Added 2 files.")
                == "Переслано из «Консультационный центр» в «Офис регистратора». Добавлено 2 файла.")
        assert check_message("“Full name” is empty.") == "Поле «ФИО» пустое."
        assert check_message("Attach: Copy of your ID card.") == "Приложите: Копия удостоверения личности."
        assert document_error("No readable text found — the document is empty.") == (
            "Читаемый текст не найден — документ пустой.")
    with force_locale("kk"):
        assert routing_reason("the office responsible for this form") == "осы нысанға жауапты бөлім"
    # unknown text (an office note, an old message) is shown as it is
    with force_locale("ru"):
        assert routing_reason("something new") == "something new"


def test_deadline_texts_follow_the_language():
    from uniflow.deadlines import due_info
    future = dt.date.today() + dt.timedelta(days=30)
    with force_locale("ru"):
        assert due_info(future)["text"].startswith("Срок ")
    with force_locale("kk"):
        assert due_info(future)["text"].startswith("Мерзімі ")


def test_javascript_texts_are_sent_to_the_browser():
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    keys = catalog_check.js_keys(os.path.join(root, "static"), os.path.join(root, "templates"))
    assert "Could not delete." in keys and "%(num)d day ago" in keys
    assert keys <= set(l10n.catalog("ru")) and keys <= set(l10n.catalog("kk"))


# ---------------------------------------------------------------------------
# Through the web app
# ---------------------------------------------------------------------------
def test_switcher_sets_the_language_of_the_pages(client):
    assert 'lang="en"' in client.get("/login").data.decode()
    resp = client.get("/lang/kk?next=/login")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")
    html = client.get("/login").data.decode()
    assert '<html lang="kk"' in html and "Кіру" in html
    client.get("/lang/ru?next=/login")
    assert "Войти" in client.get("/login").data.decode()


def test_switcher_never_redirects_to_another_site(client):
    assert client.get("/lang/ru?next=//evil.example").headers["Location"].endswith("/")
    assert client.get("/lang/ru?next=https://evil.example").headers["Location"].endswith("/")


def test_browser_language_is_used_until_the_user_chooses(client):
    html = client.get("/login", headers={"Accept-Language": "ru-RU,ru;q=0.9,en;q=0.5"}).data.decode()
    assert '<html lang="ru"' in html
    client.get("/lang/en?next=/login")
    html = client.get("/login", headers={"Accept-Language": "ru-RU"}).data.decode()
    assert '<html lang="en"' in html


def test_javascript_catalog(client):
    body = client.get("/i18n/ru.js").data.decode()
    assert "window.t" in body and "Не удалось удалить." in body
    assert "window.t" in client.get("/i18n/en.js").data.decode()


def test_api_messages_follow_the_language(client):
    client.get("/lang/ru")
    resp = client.post("/api/login", json={"email": "nobody@uniflow.edu", "password": "wrong-password"})
    assert resp.status_code == 401 and resp.get_json()["error"] == "Неверная почта или пароль."


def test_language_is_saved_with_the_account_and_used_for_notifications(app, client):
    from .helpers import register
    from uniflow.extensions import db
    from uniflow.models import User
    from uniflow.notifications import notify

    client.get("/lang/kk")
    assert register(client).status_code == 201
    with app.app_context():
        user = User.query.filter_by(email="student@stu.uniflow.edu").one()
        assert user.language == "kk"
        # written in Kazakh even though the current request (none here) is English
        note = notify(user, None, "test", lambda: _("Your request was approved."), lambda: _("Log in"))
        db.session.commit()
        assert note.title == "Өтініміңіз мақұлданды." and note.body == "Кіру"
    client.get("/lang/ru")
    with app.app_context():
        assert User.query.filter_by(email="student@stu.uniflow.edu").one().language == "ru"

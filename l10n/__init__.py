"""Interface languages of UniFlow: English (the source language), Russian and Kazakh.

No Flask here, so the AI layer (ai/) and the web app (uniflow/) both use it.

- Texts are written in English in the code and wrapped: _("Save"), _("Due %(date)s", date=d),
  ngettext("%(num)d file", "%(num)d files", n). The English text is the key of the catalogs
  l10n/catalogs/ru.json and kk.json: {"Save": "Сохранить", "%(num)d file": ["%(num)d файл",
  "%(num)d файла", "%(num)d файлов"]}. A text without a translation is shown in English.
- The current language lives in a context variable: the web app sets it for every request
  (uniflow/i18n.py), force_locale() switches it for a notification written to someone else.
- Placeholders use the %(name)s syntax everywhere (Python, Jinja, JavaScript), so one catalog
  serves all three. A literal percent sign is written %% in texts that have placeholders and
  in every template text.
- `python -m l10n.check` (tests/test_i18n.py) finds texts that are wrapped but not translated.
"""
import contextvars
import json
import os
from contextlib import contextmanager

LANGUAGES = {"en": "English", "ru": "Русский", "kk": "Қазақша"}
SHORT_NAMES = {"en": "EN", "ru": "RU", "kk": "KZ"}
DEFAULT = "en"
# Browser / BCP 47 locale for dates in JavaScript
BROWSER_LOCALES = {"en": "en-GB", "ru": "ru-RU", "kk": "kk-KZ"}

CATALOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalogs")
_current = contextvars.ContextVar("uniflow_language", default=DEFAULT)
_catalogs = {}


def normalize(value):
    """'ru', 'ru-RU', 'RU', 'kz', 'kk_KZ' -> a supported code, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    code = value.strip().lower().replace("_", "-").split("-")[0]
    code = {"kz": "kk", "qq": "kk"}.get(code, code)
    return code if code in LANGUAGES else None


def catalog(lang):
    """{english: translation} of a language ({} for English)."""
    if lang == DEFAULT or lang not in LANGUAGES:
        return {}
    if lang not in _catalogs:
        path = os.path.join(CATALOG_DIR, f"{lang}.json")
        try:
            with open(path, encoding="utf-8") as fh:
                _catalogs[lang] = json.load(fh)
        except FileNotFoundError:
            _catalogs[lang] = {}
    return _catalogs[lang]


def reload_catalogs():
    _catalogs.clear()


def get_locale():
    return _current.get()


def set_locale(lang):
    """Make `lang` the current language; returns a token for reset_locale()."""
    return _current.set(normalize(lang) or DEFAULT)


def reset_locale(token):
    _current.reset(token)


@contextmanager
def force_locale(lang):
    """Write a text in another language, e.g. a notification in its recipient's language."""
    token = set_locale(lang)
    try:
        yield
    finally:
        _current.reset(token)


def plural_index(lang, n):
    """Index of the plural form for the number n (gettext rules)."""
    try:
        n = abs(int(n))
    except (TypeError, ValueError):
        n = 0
    if lang == "ru":
        if n % 10 == 1 and n % 100 != 11:
            return 0
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return 1
        return 2
    if lang == "kk":
        return 0          # Kazakh nouns do not change after a number: "2 файл"
    return 0 if n == 1 else 1


def translate(msgid):
    """The translation of msgid in the current language (no formatting)."""
    value = catalog(get_locale()).get(msgid)
    if isinstance(value, list):
        value = value[0] if value else None
    return value or msgid


def translate_plural(singular, plural, n):
    lang = get_locale()
    value = catalog(lang).get(singular)
    if isinstance(value, list) and value:
        return value[min(plural_index(lang, n), len(value) - 1)]
    if isinstance(value, str) and value:
        return value
    return singular if n == 1 else plural


def gettext(msgid, **variables):
    text = translate(msgid)
    return text % variables if variables else text


def ngettext(singular, plural, n, **variables):
    variables.setdefault("num", n)
    return translate_plural(singular, plural, n) % variables


def N_(msgid):
    """Mark a text for translation without translating it now (constants, labels).
    Translate it where it is shown: _(STATUS_LABELS[status])."""
    return msgid


_ = gettext

"""Interface language for the web app (English, Russian, Kazakh), see l10n/.

Which language a request gets, first match wins:
1. the "lang" cookie (set by the language switcher, /lang/<code>, and at login);
2. the browser's Accept-Language header;
3. English.
The switcher also saves the choice in users.language, so notifications and emails to the
person are written in their language.

Templates: {{ _("Text") }}, {{ _("Due %(date)s", date=d) }}, {{ ngettext(...) }} (Jinja's i18n
extension, "newstyle": values are escaped). JavaScript: /i18n/<code>.js defines t() and tn()
with the texts the scripts use."""
import hashlib
import json

from flask import Blueprint, Response, current_app, g, redirect, request, session

import l10n
from l10n import BROWSER_LOCALES, LANGUAGES, SHORT_NAMES
from l10n.check import js_keys

bp = Blueprint("i18n", __name__)
COOKIE = "lang"
COOKIE_AGE = 365 * 24 * 3600

def choose_language():
    lang = l10n.normalize(request.cookies.get(COOKIE))
    if lang:
        return lang
    best = request.accept_languages.best_match(["en", "ru", "kk", "kz"]) if request.accept_languages else None
    return l10n.normalize(best) or l10n.DEFAULT


def safe_next(value):
    """Only a local path: never redirect to another site."""
    if isinstance(value, str) and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


def _js_catalog(lang):
    cache = current_app.extensions.setdefault("i18n_js", {})
    if lang not in cache:
        keys = js_keys(current_app.static_folder, current_app.template_folder)
        messages = {k: v for k, v in l10n.catalog(lang).items() if k in keys}
        payload = json.dumps(messages, ensure_ascii=False, sort_keys=True)
        body = JS_RUNTIME.replace("__LANG__", json.dumps(lang)).replace(
            "__LOCALE__", json.dumps(BROWSER_LOCALES[lang])).replace("__MESSAGES__", payload)
        cache[lang] = (body, hashlib.sha1(body.encode("utf-8")).hexdigest()[:10])
    return cache[lang]


def catalog_version(lang):
    return _js_catalog(lang)[1]


@bp.get("/i18n/<code>.js")
def js_catalog(code):
    lang = l10n.normalize(code) or l10n.DEFAULT
    body, version = _js_catalog(lang)
    resp = Response(body, mimetype="application/javascript")
    resp.headers["Cache-Control"] = "public, max-age=86400" if request.args.get("v") == version else "no-cache"
    return resp


@bp.get("/lang/<code>")
def set_language(code):
    """The language switcher: remember the choice and go back to the page."""
    lang = l10n.normalize(code) or l10n.DEFAULT
    resp = redirect(safe_next(request.args.get("next")))
    resp.set_cookie(COOKIE, lang, max_age=COOKIE_AGE, samesite="Lax", httponly=False,
                    secure=current_app.config.get("SESSION_COOKIE_SECURE", False))
    if session.get("user_id"):
        from .auth import load_current_user
        from .extensions import db
        user = load_current_user()
        if user is not None and user.language != lang:
            user.language = lang
            db.session.commit()
    return resp


def remember_language(user, response=None):
    """At login: the account's saved language wins over the browser's; a first choice is saved."""
    from .extensions import db
    if user.language:
        if response is not None:
            response.set_cookie(COOKIE, user.language, max_age=COOKIE_AGE, samesite="Lax",
                                secure=current_app.config.get("SESSION_COOKIE_SECURE", False))
        return user.language
    user.language = l10n.get_locale()
    db.session.commit()
    return user.language


def init_app(app):
    app.register_blueprint(bp)
    app.jinja_env.add_extension("jinja2.ext.i18n")
    app.jinja_env.install_gettext_callables(gettext=l10n.translate, ngettext=l10n.translate_plural, newstyle=True)

    @app.before_request
    def _set_language():
        g.language_token = l10n.set_locale(choose_language())

    @app.teardown_request
    def _reset_language(exc=None):
        token = g.pop("language_token", None)
        if token is not None:
            try:
                l10n.reset_locale(token)
            except ValueError:   # created in another context: just go back to the default
                l10n.set_locale(l10n.DEFAULT)

    from . import i18n_text
    app.jinja_env.globals.update(
        tr=i18n_text.tr, routing_reason=i18n_text.routing_reason, check_warning=i18n_text.check_message,
        history_note=i18n_text.history_note, status_label=i18n_text.status_label,
        document_status_label=i18n_text.document_status_label, doc_type_label=i18n_text.doc_type_label,
        category_label=i18n_text.category_label, attachment_label=i18n_text.attachment_label)

    @app.context_processor
    def _language_context():
        lang = l10n.get_locale()
        return {"current_lang": lang, "languages": LANGUAGES, "language_short": SHORT_NAMES,
                "browser_locale": BROWSER_LOCALES[lang], "i18n_version": catalog_version(lang),
                "student_domain": current_app.config.get("STUDENT_EMAIL_DOMAIN", "uniflow.edu"),
                "max_file_mb": current_app.config.get("MAX_FILE_SIZE", 20 * 1024 * 1024) // (1024 * 1024)}


# The JavaScript side: t('Text', {name: v}) and tn('%(num)d file', '%(num)d files', n).
JS_RUNTIME = """/* UniFlow interface texts (generated) */
(function () {
  var LANG = __LANG__, MESSAGES = __MESSAGES__;
  function pluralIndex(n) {
    n = Math.abs(parseInt(n, 10) || 0);
    if (LANG === 'ru') {
      if (n % 10 === 1 && n % 100 !== 11) return 0;
      if (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14)) return 1;
      return 2;
    }
    if (LANG === 'kk') return 0;
    return n === 1 ? 0 : 1;
  }
  function format(text, vars) {
    if (!vars) return text;
    return text.replace(/%\\(([a-z_]+)\\)[sd]/g, function (m, key) {
      return Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : m;
    }).replace(/%%/g, '%');
  }
  window.UF_LANG = LANG;
  window.UF_LOCALE = __LOCALE__;
  window.t = function (text, vars) {
    var tr = MESSAGES[text];
    if (Array.isArray(tr)) tr = tr[0];
    return format(tr || text, vars);
  };
  window.tn = function (singular, plural, n, vars) {
    var tr = MESSAGES[singular], text;
    if (Array.isArray(tr) && tr.length) text = tr[Math.min(pluralIndex(n), tr.length - 1)];
    else if (typeof tr === 'string' && tr) text = tr;
    else text = n === 1 ? singular : plural;
    vars = vars || {};
    if (!('num' in vars)) vars.num = n;
    return format(text, vars);
  };
})();
"""

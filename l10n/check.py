"""Which interface texts exist, and are they all translated?

    python -m l10n.check                 report for ru and kk (exit code 1 if something is wrong)
    python -m l10n.check --missing ru    print the untranslated texts of one language as JSON
    python -m l10n.check --unused        also list catalog entries no longer used in the code

A text is collected from:
- Python (uniflow/, ai/, l10n/): _("..."), gettext("..."), N_("..."), ngettext("...", "...", n);
- templates: {{ _("...") }}, {{ ngettext(...) }} (Jinja's own extractor);
- JavaScript: t('...') and tn('...', '...', n) in static/*.js and in inline <script> blocks;
- the data kept in English and translated when shown (tr()): office and faculty names, form
  titles, descriptions, fields, deadlines and windows, required documents, the knowledge base
  (questions, answers, steps, documents), checklist goals and hints, document types, search
  concepts. These are read from the source files with `ast`, so no database and no Flask are
  needed.

Checks: every text has a translation; the translation keeps the same %(name)s placeholders;
a plural text has a list (ru: 3 forms, kk: 1 or more); a template text with a literal % uses %%.
"""
import ast
import json
import os
import re
import sys

from . import CATALOG_DIR, LANGUAGES, DEFAULT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_DIRS = ("uniflow", "ai", "l10n")
GETTEXT = {"_", "gettext", "N_"}
PLURAL = {"ngettext"}
PLURAL_FORMS = {"ru": 3, "kk": 1}
PLACEHOLDER_RE = re.compile(r"%\((\w+)\)[sd]")

# t('...') / tn('...', '...', n) in JavaScript
JS_CALL_RE = re.compile(r"""\b(?:t|tn)\(\s*(['"])((?:\\.|(?!\1).)*)\1(?:\s*,\s*(['"])((?:\\.|(?!\3).)*)\3)?""")
JS_PLURAL_RE = re.compile(r"""\btn\(\s*(['"])((?:\\.|(?!\1).)*)\1\s*,\s*(['"])((?:\\.|(?!\3).)*)\3""")


def _path(*parts):
    return os.path.join(ROOT, *parts)


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


# ---------------------------------------------------------------------------
# Python
# ---------------------------------------------------------------------------
def _const(node):
    """The string of a literal ("a" or "a" "b"), else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def python_messages(path):
    out = {}
    tree = ast.parse(_read(path), filename=path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name in GETTEXT:
            text = _const(node.args[0])
            if text:
                out.setdefault(text, None)
        elif name in PLURAL and len(node.args) >= 2:
            one, many = _const(node.args[0]), _const(node.args[1])
            if one and many:
                out[one] = many
    return out


def python_files():
    for folder in PY_DIRS:
        for dirpath, _dirs, files in os.walk(_path(folder)):
            if "__pycache__" in dirpath:
                continue
            for name in sorted(files):
                if name.endswith(".py"):
                    yield os.path.join(dirpath, name)


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
def template_messages(path):
    from jinja2 import Environment
    env = Environment(extensions=["jinja2.ext.i18n"])
    out = {}
    for _line, func, message in env.extract_translations(_read(path), gettext_functions=("_", "gettext", "ngettext")):
        if isinstance(message, tuple):
            one, many = (message + (None, None))[:2]
            if isinstance(one, str) and isinstance(many, str):
                out[one] = many
            elif isinstance(one, str):
                out.setdefault(one, None)
        elif isinstance(message, str) and message:
            out.setdefault(message, None)
    return out


# ---------------------------------------------------------------------------
# JavaScript
# ---------------------------------------------------------------------------
def js_unescape(text):
    if "\\" not in text:
        return text
    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)",
                  lambda m: chr(int(m.group(1)[1:], 16)) if m.group(1)[0] == "u" and len(m.group(1)) == 5
                  else {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), text)


def js_sources(static_folder, template_folder=None):
    """(name, code) of every script: static/*.js and the inline <script> blocks of templates."""
    folders = [(static_folder, ".js")] + ([(template_folder, ".html")] if template_folder else [])
    for folder, suffix in folders:
        for name in sorted(os.listdir(folder)):
            if name.endswith(suffix):
                text = _read(os.path.join(folder, name))
                if suffix == ".html":
                    text = "\n".join(re.findall(r"<script>(.*?)</script>", text, flags=re.S))
                yield name, text


def js_keys(static_folder, template_folder=None):
    """The texts the scripts translate (the keys sent to the browser)."""
    keys = set()
    for _name, text in js_sources(static_folder, template_folder):
        for m in JS_CALL_RE.finditer(text):
            keys.add(js_unescape(m.group(2)))
    return keys


def js_messages(static_folder, template_folder):
    out = {}
    for _name, text in js_sources(static_folder, template_folder):
        for m in JS_CALL_RE.finditer(text):
            out.setdefault(js_unescape(m.group(2)), None)
        for m in JS_PLURAL_RE.finditer(text):
            out[js_unescape(m.group(2))] = js_unescape(m.group(4))
    return out


# ---------------------------------------------------------------------------
# Data kept in English (translated with tr() when shown)
# ---------------------------------------------------------------------------
def module_constants(path, names):
    """Module-level constants of a source file, evaluated as literals. Names of other constants
    of the same file used inside (e.g. STUDENT_DEAN) are resolved too."""
    tree = ast.parse(_read(path), filename=path)
    env, found = {}, {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
            try:
                env[target] = eval(compile(ast.Expression(node.value), path, "eval"),  # noqa: S307 - own files
                                   {"__builtins__": {"frozenset": frozenset, "set": set, "dict": dict,
                                                     "list": list, "tuple": tuple}}, dict(env))
            except Exception:  # noqa: BLE001 - not a literal (a function call): skip it
                continue
            if target in names:
                found[target] = env[target]
    return found


def _strings(value):
    """Every non-empty string inside a str / list / tuple."""
    if isinstance(value, str):
        if value.strip():
            yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def data_messages():
    texts = []
    kd = module_constants(_path("uniflow", "knowledge_data.py"),
                          {"CATEGORIES", "SUBMISSION_METHODS", "FORMS", "FAQ", "FAQ_DETAILS", "REQUIRED_DOCUMENTS"})
    texts += kd["CATEGORIES"].values()
    texts += [v for v in kd["SUBMISSION_METHODS"].values() if v]
    for form in kd["FORMS"]:
        texts += [form["title"], form["description"], form.get("deadline")]
        texts += list(_strings(form.get("fields")))
        texts += [w.get("label") for w in form.get("windows") or []]
    for entry in kd["FAQ"]:
        texts += [entry["question"], entry["answer"]]
        texts += list(_strings(entry.get("steps"))) + list(_strings(entry.get("documents")))
    for details in kd["FAQ_DETAILS"].values():
        texts += list(_strings(details.get("steps"))) + list(_strings(details.get("documents")))
    for docs in kd["REQUIRED_DOCUMENTS"].values():
        texts += [d["label"] for d in docs]

    cd = module_constants(_path("uniflow", "checklist_data.py"), {"GOALS", "FORM_ITEM", "SLOT_RULES"})
    for goal in cd["GOALS"]:
        texts += [goal["title"], goal["description"]]
    texts += [cd["FORM_ITEM"]["label"], cd["FORM_ITEM"]["hint"]]
    texts += [rule.get("hint") for rule in cd["SLOT_RULES"].values()]

    texts += module_constants(_path("ai", "schema.py"), {"TYPE_LABELS"})["TYPE_LABELS"].values()
    texts += [c[0] for c in module_constants(_path("ai", "thesaurus.py"), {"CONCEPTS"})["CONCEPTS"].values()]
    for code, name, faculty in module_constants(_path("uniflow", "cli.py"), {"DEPARTMENTS"})["DEPARTMENTS"]:
        texts += [name, faculty]
    texts += module_constants(_path("uniflow", "profile.py"), {"FACULTIES"})["FACULTIES"]
    texts.append(module_constants(_path("uniflow", "models.py"), {"STUDENT_DEAN_LABEL"})["STUDENT_DEAN_LABEL"])
    return {t: None for t in texts if isinstance(t, str) and t.strip()}


# ---------------------------------------------------------------------------
# All texts, and the checks
# ---------------------------------------------------------------------------
def collect():
    """{english text: plural english text or None} of the whole app, and where each was found."""
    messages, origin = {}, {}

    def add(found, where):
        for text, plural in found.items():
            if plural or text not in messages:
                messages[text] = plural or messages.get(text)
            origin.setdefault(text, where)

    for path in python_files():
        add(python_messages(path), os.path.relpath(path, ROOT))
    templates = _path("templates")
    for name in sorted(os.listdir(templates)):
        if name.endswith(".html"):
            add(template_messages(os.path.join(templates, name)), f"templates/{name}")
    add(js_messages(_path("static"), templates), "static")
    add(data_messages(), "data")
    return messages, origin


def load(lang):
    path = os.path.join(CATALOG_DIR, f"{lang}.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def problems(lang, messages=None, catalog=None):
    """[(kind, text, detail)] for one language: missing, placeholders, plural."""
    messages = messages if messages is not None else collect()[0]
    catalog = catalog if catalog is not None else load(lang)
    out = []
    for text, plural in sorted(messages.items()):
        value = catalog.get(text)
        if not value:
            out.append(("missing", text, ""))
            continue
        forms = value if isinstance(value, list) else [value]
        if plural is not None and not isinstance(value, list):
            out.append(("plural", text, "needs a list of forms"))
        if isinstance(value, list) and len(value) < PLURAL_FORMS.get(lang, 1):
            out.append(("plural", text, f"needs {PLURAL_FORMS[lang]} forms"))
        wanted = set(PLACEHOLDER_RE.findall(text)) | set(PLACEHOLDER_RE.findall(plural or ""))
        for form in forms:
            if not isinstance(form, str) or not form:
                out.append(("empty", text, ""))
                continue
            have = set(PLACEHOLDER_RE.findall(form))
            # a plural form may leave out %(num)s ("один файл"), every other placeholder must stay
            if have - wanted or (wanted - have) - ({"num"} if plural else set()):
                out.append(("placeholders", text, form))
            if ("%%" in text) != ("%%" in form):
                out.append(("percent", text, form))
    return out


def unused(lang, messages=None):
    messages = messages if messages is not None else collect()[0]
    return sorted(set(load(lang)) - set(messages))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    messages, origin = collect()
    if argv[:1] == ["--missing"] and len(argv) > 1:
        lang = argv[1]
        missing = {t: ([t, messages[t], messages[t]] if messages[t] else "")
                   for kind, t, _d in problems(lang, messages) if kind == "missing"}
        json.dump(missing, sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0
    failed = False
    print(f"{len(messages)} interface texts")
    for lang in LANGUAGES:
        if lang == DEFAULT:
            continue
        found = problems(lang, messages)
        failed = failed or bool(found)
        print(f"{lang}: {len(load(lang))} translations, {len(found)} problems")
        for kind, text, detail in found[:40]:
            print(f"  [{kind}] {text[:90]!r} ({origin.get(text)}) {detail[:60]!r}")
        if "--unused" in argv:
            for text in unused(lang, messages):
                print(f"  [unused] {text[:90]!r}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

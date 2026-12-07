"""Document checklist logic. Pure functions: no Flask, no database.

    build_checklist(items, docs, profile_name, choices=None, today=None) -> {
        "items":    [{key, label, hint, status, document, problems, notes, candidates}],
        "progress": {done, total, percent},
        "ready":    bool,
    }

items  [{key, label, hint, rule}]   (rule: see uniflow/checklist_data.py;
                                     the "form" item has rule["form"] for the US9 check)
docs   [{id, filename, ext, status, error, doc_type, text, fields, uploaded_at}]
choices {item_key: doc_id} — documents the user picked by hand (win over automatic matching)

status: "ok" (present, readable, checks passed) | "problem" (present, but something is
wrong — listed in problems) | "missing" (no fitting document).
Every document is used for at most one item.
"""
import re
from datetime import date
from difflib import SequenceMatcher

from l10n import _, ngettext

from .form_check import check_form

# ---------------------------------------------------------------------------
# Names: an ID shows "МЫРЗАҒАЛИ АҚСЛУ", the profile says "Myrzagali Akslu".
# ---------------------------------------------------------------------------
_TRANSLIT = {
    "а": "a", "ә": "a", "б": "b", "в": "v", "г": "g", "ғ": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "i", "к": "k", "қ": "k", "л": "l", "м": "m", "н": "n",
    "ң": "n", "о": "o", "ө": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ұ": "u",
    "ү": "u", "ф": "f", "х": "kh", "һ": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "",
    "ы": "y", "і": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}
# label words around a name ("ФИО: ...", "Full name: ..."), after transliteration
_NOT_NAME = {"full", "name", "fio", "aty", "zhoni", "tegi", "familiya", "imya", "otchestvo"}


def name_tokens(name):
    low = (name or "").lower()
    latin = "".join(_TRANSLIT.get(ch, ch) for ch in low)
    return [t for t in re.findall(r"[a-z]+", latin) if len(t) > 1 and t not in _NOT_NAME]


def _close(a, b):
    return a == b or SequenceMatcher(None, a, b).ratio() >= 0.8


def names_match(a, b):
    """True if two names are the same person (any order, Cyrillic or Latin,
    small spelling differences, a patronymic on one side only)."""
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return True  # nothing to compare
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    hits = sum(1 for t in short if any(_close(t, u) for u in long_))
    return hits >= min(2, len(short))


# ---------------------------------------------------------------------------
# Dates written on documents
# ---------------------------------------------------------------------------
_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), ("y", "m", "d")),
    (re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b"), ("d", "m", "y")),
]


def parse_date(value):
    for pattern, order in _DATE_PATTERNS:
        m = pattern.search(value or "")
        if m:
            parts = dict(zip(order, (int(x) for x in m.groups())))
            try:
                return date(parts["y"], parts["m"], parts["d"])
            except ValueError:
                return None
    return None


def _fmt(d):
    return d.strftime("%d.%m.%Y")


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------
IMAGE_EXTS = {"jpg", "png"}


def _haystack(doc):
    return f"{doc.get('filename') or ''}\n{doc.get('text') or ''}".lower()


def match_score(rule, doc):
    """How well a document fits an item (0 = does not fit)."""
    hay = _haystack(doc)
    keywords = rule.get("keywords") or []
    has_keyword = any(k in hay for k in keywords)

    if rule.get("form"):  # the completed form: the template's title or code must be in it
        form = rule["form"]
        if doc.get("status") == "failed":
            return 0
        if form["code"].lower() in hay or form["title"].lower() in hay:
            return 5
        return 0
    if rule.get("image_only"):
        if doc.get("ext") not in IMAGE_EXTS:
            return 0
        if has_keyword:
            return 4
        return 1 if not (doc.get("text") or "").strip() else 0
    if doc.get("status") == "failed":  # unreadable: only the file name can tell what it is
        return 1 if has_keyword else 0
    if keywords and not has_keyword:
        return 0
    if doc.get("doc_type") not in rule.get("doc_types", []):
        return 0
    return 2 + (2 if has_keyword else 0) + (1 if doc.get("doc_type") == rule["doc_types"][0] else 0)


def _assign(items, docs, choices):
    by_id = {d["id"]: d for d in docs}
    taken, result = set(), {}
    for item in items:  # hand-picked documents first
        doc_id = (choices or {}).get(item["key"])
        if doc_id in by_id and doc_id not in taken:
            result[item["key"]] = by_id[doc_id]
            taken.add(doc_id)
    pairs = []
    for item in items:
        if item["key"] in result:
            continue
        for doc in docs:
            score = match_score(item["rule"], doc)
            if score:
                pairs.append((score, doc.get("uploaded_at") or "", item["key"], doc))
    pairs.sort(key=lambda p: (p[0], p[1]), reverse=True)  # best fit, then newest
    for _score, _when, key, doc in pairs:
        if key not in result and doc["id"] not in taken:
            result[key] = doc
            taken.add(doc["id"])
    return result


# ---------------------------------------------------------------------------
# Checks of one matched document
# ---------------------------------------------------------------------------
def check_document(rule, doc, profile_name, today):
    problems, notes = [], []
    if doc.get("status") == "failed":
        problems.append(_("The file cannot be read: %(reason)s Upload a clearer scan or photo.",
                          reason=doc.get("error") or _("unknown reason.")))
        return problems, notes
    fields = doc.get("fields") or {}

    if rule.get("form"):  # US9 messages stay in English here; the API translates them
        result = check_form(doc.get("text") or "", rule["form"], account_name=profile_name)
        problems += [i["message"] for i in result["issues"]]
        notes += result["warnings"]
        return problems, notes

    if rule.get("name_check") and profile_name:
        written = fields.get("full_name")
        if not written:
            notes.append(_("The name was not found on the document — check it yourself."))
        elif not names_match(written, profile_name):
            problems.append(_("The name on the document (“%(written)s”) does not match your profile "
                              "(“%(profile)s”).", written=written, profile=profile_name))
    if rule.get("check_expiry"):
        expiry = parse_date(fields.get("expiry_date"))
        if expiry and expiry < today:
            problems.append(_("The document expired on %(date)s.", date=_fmt(expiry)))
    if rule.get("max_age_days"):
        issued = parse_date(fields.get("issue_date"))
        if issued and (today - issued).days > rule["max_age_days"]:
            problems.append(ngettext("Issued on %(date)s — it must be newer than %(num)s day.",
                                     "Issued on %(date)s — it must be newer than %(num)s days.",
                                     rule["max_age_days"], date=_fmt(issued)))
        elif not issued:
            notes.append(_("The issue date was not found — make sure the document is recent."))
    return problems, notes


def build_checklist(items, docs, profile_name, choices=None, today=None):
    today = today or date.today()
    assigned = _assign(items, docs, choices)
    out = []
    for item in items:
        doc = assigned.get(item["key"])
        candidates = [{"id": d["id"], "filename": d["filename"]}
                      for d in docs if match_score(item["rule"], d) or (choices or {}).get(item["key"]) == d["id"]]
        entry = {"key": item["key"], "label": item["label"], "hint": item.get("hint"),
                 "status": "missing", "document": None, "problems": [], "notes": [],
                 "candidates": candidates, "picked": (choices or {}).get(item["key"])}
        if doc:
            problems, notes = check_document(item["rule"], doc, profile_name, today)
            entry.update(status="problem" if problems else "ok", problems=problems, notes=notes,
                         document={k: doc.get(k) for k in ("id", "filename", "doc_type_label", "uploaded_at",
                                                            "text_source")})
        out.append(entry)
    done = sum(1 for e in out if e["status"] == "ok")
    total = len(out)
    return {"items": out,
            "progress": {"done": done, "total": total, "percent": round(done * 100 / total) if total else 0},
            "ready": total > 0 and done == total}


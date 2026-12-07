"""US6: load the prepared forms and FAQ (uniflow/knowledge_data.py) into
PostgreSQL and read them back for search.

`seed_knowledge()` is idempotent: rows are matched by `code`, changed rows
are updated, rows whose code disappeared from the data file are deactivated
(never deleted, so old chat messages keep pointing at something). Each form
gets a generated DOCX template stored in `university_forms.file_data`.
"""
import io

from ai.routing import dean_for_faculty
from l10n import N_, _

from .extensions import db
from .deadlines import PROCESSING_DAYS, parse_windows, window_state
from .knowledge_data import (CATEGORIES, DEFAULT_ROUTE, FAQ, FAQ_DETAILS, FORMS, REQUIRED_DOCUMENTS, ROUTING_RULES,
                             LONG_PROCESSING, LONG_PROCESSING_DAYS, SUBMISSION_METHODS,
                             STUDENT_DEAN)
from .models import STUDENT_DEAN_LABEL, Department, FaqEntry, RoutingRule, UniversityForm

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SAMPLE_NOTE = ("Sample form prepared for the UniFlow demo. Check the current version with the office "
               "before submitting.")
COMMON_FIELDS = [N_("Full name"), N_("Student ID"), N_("Faculty / program, course (year)"), N_("Phone"), N_("Email")]


def category_name(code):
    """English category name (search index, stored data)."""
    return CATEGORIES.get(code, code.replace("_", " ").title())


def category_label(code):
    """Category name in the current UI language."""
    return _(category_name(code))


# ---------------------------------------------------------------------------
# DOCX template
# ---------------------------------------------------------------------------
def template_fields(category, fields):
    """The fill-in lines of a form template, without Date / Signature."""
    common = COMMON_FIELDS if category != "admission" else [N_("Full name"), N_("ID number"), N_("Phone"), N_("Email")]
    return common + list(fields or [])


def form_labels(form):
    """US9: every line the completed form must have (model or dict)."""
    category = form["category"] if isinstance(form, dict) else form.category
    fields = form.get("fields") if isinstance(form, dict) else form.fields
    return template_fields(category, fields) + [N_("Date")]


def profile_values(user):
    """Autofill: template line -> value from the user's profile (only known values)."""
    if user is None:
        return {}
    study = " / ".join(x for x in (user.faculty, user.program) if x)
    if user.year_of_study:
        study = f"{study}, {user.year_of_study} year" if study else f"{user.year_of_study} year"
    values = {
        "Full name": user.full_name,
        "Student ID": user.student_id,
        "Faculty / program, course (year)": study,
        "Phone": user.phone,
        "Email": user.email,
    }
    return {k: v for k, v in values.items() if v}


def university_name():
    """UNIVERSITY_NAME from the config (outside an app context: the default)."""
    from flask import current_app, has_app_context
    return current_app.config.get("UNIVERSITY_NAME", "UniFlow University") if has_app_context() else "UniFlow University"


def build_form_docx(form, department_name=None, values=None):
    """A simple fill-in template: addressee, title, blank lines, signature.
    `values` ({line: text}) pre-fills lines from the student profile; the other
    lines stay blank. A filled line looks exactly like a hand-filled one, so the
    US9 check reads it the same way."""
    values = values or {}
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    d = docx.Document()
    d.core_properties.title = form["title"]
    d.core_properties.author = "UniFlow"

    head = d.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    head.add_run(f"To: {department_name or 'the responsible office'}\n{university_name()}")

    title = d.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(form["title"].upper())
    run.bold = True

    d.add_paragraph(form["description"])
    for label in template_fields(form["category"], form.get("fields")):
        d.add_paragraph(f"{label}: {values[label]}" if values.get(label)
                        else f"{label}: ________________________________________")
    d.add_paragraph("")
    d.add_paragraph("Date: ____________________        Signature: ____________________")
    note = d.add_paragraph()
    note_run = note.add_run(f"{form['code']} · {SAMPLE_NOTE}")
    note_run.italic = True

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Seed
# ---------------------------------------------------------------------------
def seed_knowledge(report=None):
    """Upsert forms and FAQ entries. Returns (forms_count, faq_count).
    Run after the departments are seeded so forms can reference them.
    `report` (a dict, optional) receives what changed in the routing rules."""
    departments = {d.code: d for d in Department.query.all()}

    existing = {f.code: f for f in UniversityForm.query.all()}
    for item in FORMS:
        dep = departments.get(item["department"])
        office_name = dep.name if dep else (STUDENT_DEAN_LABEL if item["department"] == STUDENT_DEAN else None)
        form = existing.pop(item["code"], None) or UniversityForm(code=item["code"])
        form.title = item["title"]
        form.description = item["description"]
        form.category = item["category"]
        form.keywords = list(item["keywords"])
        form.department_id = dep.id if dep else None
        form.url = item.get("url")
        form.submission_method = item.get("submission_method", "uniflow")
        form.deadline = item.get("deadline")
        parse_windows(item.get("windows"))   # a wrong date stops the seed here, not in a student's browser
        form.windows = [dict(w) for w in item.get("windows") or []]
        form.processing_days = processing_days_of(item["code"])
        if form.submission_method == "uniflow":
            form.file_name = f"{item['code'].lower()}.docx"
            form.file_mime = DOCX_MIME
            form.file_data = build_form_docx(item, office_name)
        else:   # done in the portal / an online form: no template to fill in
            form.file_name = form.file_mime = form.file_data = None
        form.required_documents = [dict(d) for d in REQUIRED_DOCUMENTS.get(item["code"], [])]
        form.fields = list(item.get("fields") or [])
        form.is_active = True
        db.session.add(form)
    for stale in existing.values():
        stale.is_active = False

    existing = {e.code: e for e in FaqEntry.query.all()}
    for item in FAQ:
        entry = existing.pop(item["code"], None) or FaqEntry(code=item["code"])
        entry.category = item["category"]
        entry.question = item["question"]
        entry.answer = item["answer"]
        entry.keywords = list(item["keywords"])
        entry.form_codes = list(item.get("forms") or [])
        details = FAQ_DETAILS.get(item["code"], {})
        entry.documents = list(details.get("documents") or [])
        entry.steps = list(details.get("steps") or [])
        entry.is_active = True
        db.session.add(entry)
    for stale in existing.values():
        stale.is_active = False

    db.session.flush()
    routing = seed_routing_rules(departments)
    if report is not None:
        report["routing"] = routing
    db.session.commit()
    return len(FORMS), len(FAQ)


def routing_rule_data():
    """US11: the configured rules plus one rule per form that has an office."""
    rules = [dict(r) for r in ROUTING_RULES]
    for item in FORMS:
        if item.get("department"):
            rules.append({"name": f"Form: {item['code']}", "priority": 50, "form_code": item["code"],
                          "department": item["department"]})
    return rules


def _default_rule_fields(item, departments):
    """Column values of one seed rule, or None if its office is not seeded."""
    to_dean = item["department"] == STUDENT_DEAN
    dep = departments.get(item["department"])
    if dep is None and not to_dean:
        return None
    return {"priority": item["priority"], "form_code": item.get("form_code"), "category": item.get("category"),
            "keywords": list(item.get("keywords") or []), "department_id": None if to_dean else dep.id,
            "to_student_dean": to_dean}


def seed_routing_rules(departments=None):
    """Keep the routing rules of the seed (uniflow/knowledge_data.py) up to date:
    - a missing seed rule is added;
    - a seed rule the administrator never edited is brought back in step with the data
      (office, priority, conditions; switched on again);
    - a seed rule that is no longer in the data is switched off (not deleted);
    - rules the administrator created or saved in the editor (`customized`) are left as they are.
    Returns {"added", "updated", "retired", "kept"}: what changed."""
    departments = departments or {d.code: d for d in Department.query.all()}
    existing = {r.name: r for r in RoutingRule.query.all()}
    counts = {"added": 0, "updated": 0, "retired": 0, "kept": 0}
    seeded = set()
    for item in routing_rule_data():
        fields = _default_rule_fields(item, departments)
        if fields is None:
            continue
        seeded.add(item["name"])
        rule = existing.get(item["name"])
        if rule is None:
            db.session.add(RoutingRule(name=item["name"], is_active=True, is_default=True, **fields))
            counts["added"] += 1
            continue
        rule.is_default = True
        if rule.customized:
            counts["kept"] += 1
            continue
        if not rule.is_active or any(getattr(rule, key) != value for key, value in fields.items()):
            for key, value in fields.items():
                setattr(rule, key, value)
            rule.is_active = True
            counts["updated"] += 1
    for rule in existing.values():
        if rule.is_default and rule.name not in seeded and not rule.customized and rule.is_active:
            rule.is_active = False
            counts["retired"] += 1
    if DEFAULT_ROUTE not in departments:
        raise RuntimeError(f"Default routing department {DEFAULT_ROUTE} is not seeded.")
    return counts


def _same_target(a, b):
    return a.to_student_dean == b.to_student_dean and (a.to_student_dean or a.department_id == b.department_id)


def routing_conflicts():
    """Active rules that change where a form goes or never apply, e.g. a test rule left from a
    demo. For every active form the first matching rule without keywords decides (lower priority
    number first, then the older rule), the same as ai/routing.py. Returns a list of
    {"rule", "form", "kind": "overrides" | "never_applies", "own"}: "own" is the form's own rule."""
    rules = RoutingRule.query.filter_by(is_active=True).order_by(RoutingRule.priority, RoutingRule.id).all()
    own_rules = {r.name: r for r in RoutingRule.query.filter(RoutingRule.name.like("Form: %")).all()}
    problems, seen = [], set()
    for form in UniversityForm.query.filter_by(is_active=True).order_by(UniversityForm.code).all():
        own = own_rules.get(f"Form: {form.code}")
        if own is None or not own.is_active:
            continue   # no own office (e.g. the general application) or switched off on purpose
        plain = [r for r in rules if not r.keywords and (r.form_code or r.category)
                 and r.form_code in (None, form.code) and r.category in (None, form.category)]
        if not plain:
            continue
        winner = plain[0]
        if winner.id != own.id and not _same_target(winner, own) and (winner.id, "o") not in seen:
            seen.add((winner.id, "o"))
            problems.append({"rule": winner, "form": form, "kind": "overrides", "own": own})
        for rule in plain[1:]:
            if rule.form_code == form.code and rule.id != own.id and (rule.id, "n") not in seen:
                seen.add((rule.id, "n"))
                problems.append({"rule": rule, "form": form, "kind": "never_applies", "own": own})
    return problems


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------
def active_forms():
    return (UniversityForm.query.filter_by(is_active=True)
            .order_by(UniversityForm.category, UniversityForm.title).all())


def active_faq():
    return FaqEntry.query.filter_by(is_active=True).order_by(FaqEntry.id).all()


def form_search_item(form):
    """Plain dict for ai/search.py (keeps the ORM object under 'obj')."""
    return {"code": form.code, "title": form.title, "description": form.description,
            "category": category_name(form.category), "keywords": form.keywords or [], "obj": form}


DEAN_FORMS = frozenset(f["code"] for f in FORMS if f["department"] == STUDENT_DEAN)


def form_office_name(form):
    """Who handles the form: its office, or the dean's office of the student's faculty."""
    if form.department:
        return form.department.name
    return STUDENT_DEAN_LABEL if form.code in DEAN_FORMS else None


def student_dean_office(faculty):
    """The dean's office (Department) of a faculty as written in a profile, or None."""
    deans = Department.query.filter(Department.faculty.isnot(None)).all()
    code = dean_for_faculty(faculty, {d.code: d.faculty for d in deans})
    return next((d for d in deans if d.code == code), None)


def processing_days_of(code):
    return LONG_PROCESSING_DAYS if code in LONG_PROCESSING else PROCESSING_DAYS


def form_dict(form):
    window = window_state(form.windows)
    return {
        "id": form.id,
        "code": form.code,
        "title": _(form.title),
        "description": _(form.description),
        "category": form.category,
        "category_label": category_label(form.category),
        "department": _(form_office_name(form)) if form_office_name(form) else None,
        "url": form.url,
        "file_name": form.file_name,
        "file_url": f"/api/forms/{form.id}/file?autofill=1" if form.file_name else None,  # filled from the profile
        "required_documents": [dict(d, label=_(d["label"])) for d in form.required_documents or []],
        "submission_method": form.submission_method,
        "how_to_submit": _(SUBMISSION_METHODS[form.submission_method]) if SUBMISSION_METHODS.get(form.submission_method) else None,
        "deadline": _(form.deadline) if form.deadline else None,
        "window": window,                                   # None = accepted all year
        "processing_days": form.processing_days,
        "submit_url": (f"/requests/new?form={form.code}"
                       if form.submitted_here and (window is None or window["state"] == "open") else None),
    }

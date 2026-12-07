"""US6 Find the Required Form — API.

    GET /api/forms                  catalogue (optionally ?category=academic)
    GET /api/forms/search?q=...     forms that match the user's description
    GET /api/forms/<id>             one form
    GET /api/forms/<id>/file        the form template (DOCX); ?autofill=1 fills it from the profile
"""
import io

from flask import Blueprint, g, jsonify, request, send_file
from sqlalchemy.orm import undefer

from ai.search import MAX_QUERY_CHARS, has_meaningful_words, search_forms
from l10n import N_, _

from .auth import login_required_api, login_required_hybrid
from .errors import error
from .knowledge import (DEAN_FORMS, active_forms, build_form_docx, category_label, form_dict, form_office_name,
                        form_search_item, profile_values, student_dean_office)
from .knowledge_data import CATEGORIES
from .models import UniversityForm

bp = Blueprint("forms", __name__, url_prefix="/api/forms")

MAX_RESULTS = 5
EMPTY_QUERY_MSG = N_("Describe the form you need, for example “certificate for the military office”.")
NOT_FOUND_MSG = N_("No matching form found. Try other words (e.g. “academic leave”, “справка”, "
                   "“жатақхана”) or browse the categories below.")
VAGUE_QUERY_MSG = N_("Add a few more words about what you need, for example “transfer to another program”.")


def categories_payload():
    forms = active_forms()
    counts = {}
    for f in forms:
        counts[f.category] = counts.get(f.category, 0) + 1
    return [{"code": c, "label": category_label(c), "count": counts[c]} for c in CATEGORIES if c in counts]


@bp.get("")
@login_required_api
def list_forms():
    category = (request.args.get("category") or "").strip().lower()
    forms = active_forms()
    if category:
        forms = [f for f in forms if f.category == category]
    return jsonify({"forms": [form_dict(f) for f in forms], "categories": categories_payload()}), 200


@bp.get("/search")
@login_required_api
def search():
    query = (request.args.get("q") or "").strip()
    if not query:
        return error(_(EMPTY_QUERY_MSG), 400)
    if len(query) > MAX_QUERY_CHARS:
        return error(_("The description is too long (max %(max)s characters).", max=MAX_QUERY_CHARS), 400)

    base = {"query": query, "results": [], "categories": categories_payload()}
    if not has_meaningful_words(query):  # e.g. "I need a form"
        return jsonify({**base, "message": _(VAGUE_QUERY_MSG)}), 200

    items = [form_search_item(f) for f in active_forms()]
    ranked = search_forms(query, items, limit=MAX_RESULTS)
    results = [{**form_dict(item["obj"]),
                "match": {"score": info["score"], "matched_words": info["matched"]}}
               for item, info in ranked]
    return jsonify({**base, "results": results, "message": None if results else _(NOT_FOUND_MSG)}), 200


def get_active_form(form_id, *options):
    q = UniversityForm.query.filter_by(id=form_id, is_active=True)
    for opt in options:
        q = q.options(opt)
    return q.first()


@bp.get("/<int:form_id>")
@login_required_api
def get_form(form_id):
    form = get_active_form(form_id)
    if form is None:
        return error(_("Not found."), 404)
    return jsonify(form_dict(form)), 200


@bp.get("/<int:form_id>/file")
@login_required_hybrid
def get_form_file(form_id):
    form = get_active_form(form_id, undefer(UniversityForm.file_data))
    if form is None or form.file_data is None:
        return error(_("Not found."), 404)
    data, name = form.file_data, form.file_name
    values = profile_values(getattr(g, "user", None)) if request.args.get("autofill") == "1" else {}
    if values:  # autofill: the same template with the profile lines filled in
        item = {"code": form.code, "title": form.title, "description": form.description,
                "category": form.category, "fields": form.fields}
        office = form_office_name(form)
        if form.department is None and form.code in DEAN_FORMS:   # addressed to the student's own dean's office
            dean = student_dean_office(getattr(g.user, "faculty", None))
            office = dean.name if dean else office
        data = build_form_docx(item, office, values)
        name = (form.file_name or f"{form.code.lower()}.docx").replace(".docx", "_filled.docx")
    resp = send_file(io.BytesIO(data), mimetype=form.file_mime or "application/octet-stream",
                     download_name=name, as_attachment=True, max_age=0)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def forms_by_codes(codes):
    """Active forms for a list of codes, in the given order (used by the smart search)."""
    if not codes:
        return []
    found = {f.code: f for f in UniversityForm.query.filter(UniversityForm.code.in_(codes),
                                                            UniversityForm.is_active.is_(True))}
    return [found[c] for c in dict.fromkeys(codes) if c in found]


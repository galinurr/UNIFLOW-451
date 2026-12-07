"""Personal document checklist.

The student picks a goal ("Apply to the university", "Take academic leave", ...). UniFlow
lists the documents this goal needs and matches them with the documents the
student already uploaded (by the type found in US3 and key words), then
checks each one: readable (US2 + Gemini Vision), the name matches the profile,
the ID is not expired, the certificate is recent, the completed form is
filled in (US9 check). When everything is green the request can be submitted
with these documents attached (US8).

    GET /api/checklist                          goals with progress
    GET /api/checklist/<goal>                   the checklist of one goal
    PUT /api/checklist/<goal>/items/<item>      {"document_id": "..." | null} pick a document by hand
"""
import uuid

from flask import Blueprint, g, jsonify, request
from sqlalchemy.orm import selectinload, undefer
from sqlalchemy.orm.attributes import flag_modified

from ai.checklist import build_checklist
from ai.schema import TYPE_LABELS
from l10n import _

from .auth import login_required_api
from .checklist_data import DEFAULT_RULE, FORM_ITEM, GOALS, SLOT_RULES
from .errors import error
from .extensions import db
from .i18n_text import check_message, document_error, tr
from .knowledge import form_labels
from .models import Document, UniversityForm, UserRole

bp = Blueprint("checklist", __name__, url_prefix="/api/checklist")

GOALS_BY_KEY = {goal["key"]: goal for goal in GOALS}


def _forms():
    codes = [goal["form"] for goal in GOALS]
    return {f.code: f for f in UniversityForm.query.filter(UniversityForm.code.in_(codes),
                                                           UniversityForm.is_active.is_(True))}


def goal_items(form):
    """The completed form first, then the documents the form requires."""
    form_rule = {"form": {"code": form.code, "title": form.title, "labels": form_labels(form)}}
    items = [{"key": "form", "label": FORM_ITEM["label"], "hint": FORM_ITEM["hint"], "rule": form_rule}]
    for req in form.required_documents or []:
        rule = SLOT_RULES.get(req["key"], DEFAULT_RULE)
        items.append({"key": req["key"], "label": req["label"], "hint": rule.get("hint"), "rule": rule})
    return items


def user_documents(user_id):
    docs = (Document.query.filter_by(user_id=user_id)
            .options(undefer(Document.extracted_text), selectinload(Document.classification),
                     selectinload(Document.fields))
            .order_by(Document.uploaded_at.desc()).all())
    out = []
    for d in docs:
        c = d.classification
        out.append({
            "id": str(d.id),
            "filename": d.original_filename,
            "ext": d.file_ext,
            "status": d.status.value,
            "error": document_error(d.error_message),
            "doc_type": c.doc_type if c else None,
            "doc_type_label": tr(TYPE_LABELS.get(c.doc_type)) if c else None,
            "text": d.extracted_text or "",
            "text_source": d.text_source,
            "fields": {f.field_name: f.value for f in d.fields if f.value},
            "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else "",
        })
    return out


def goal_summary(goal, form, result=None):
    data = {k: goal[k] for k in ("key", "icon", "audience")}
    data["title"] = tr(goal["title"])
    data["description"] = tr(goal["description"])
    data["form_code"] = form.code
    data["form_title"] = tr(form.title)
    if result is not None:
        data["progress"] = result["progress"]
    return data


def localize(result):
    """Item labels and hints come from the catalogue (English); the US9 form-check messages
    of the "form" item are English too. Everything else is already in the UI language."""
    for item in result["items"]:
        item["label"] = tr(item["label"])
        item["hint"] = tr(item["hint"])
        if item["key"] == "form":
            item["problems"] = [check_message(p) for p in item["problems"]]
            item["notes"] = [check_message(n) for n in item["notes"]]
    return result


def _recommended_first(goals):
    role = "applicant" if g.user.role == UserRole.applicant else "student"
    return sorted(goals, key=lambda x: x["audience"] != role)


@bp.get("")
@login_required_api
def list_goals():
    forms = _forms()
    docs = user_documents(g.user.id)
    choices = g.user.checklist_choices or {}
    goals = []
    for goal in GOALS:
        form = forms.get(goal["form"])
        if form is None:
            continue
        result = build_checklist(goal_items(form), docs, g.user.full_name, choices.get(goal["key"]))
        goals.append(goal_summary(goal, form, result))
    return jsonify({"goals": _recommended_first(goals), "current": g.user.checklist_goal,
                    "profile_complete": g.user.profile_complete}), 200


@bp.get("/<goal_key>")
@login_required_api
def get_checklist(goal_key):
    goal = GOALS_BY_KEY.get(goal_key)
    form = _forms().get(goal["form"]) if goal else None
    if form is None:
        return error(_("Unknown goal."), 404)
    choices = (g.user.checklist_choices or {}).get(goal_key, {})
    result = localize(build_checklist(goal_items(form), user_documents(g.user.id), g.user.full_name, choices))

    for item in result["items"]:
        if item["key"] == "form" and form.file_name:
            item["template_url"] = f"/api/forms/{form.id}/file?autofill=1"
    # US8: open the request with the matched documents already attached
    docs = ",".join(f"{i['key']}:{i['document']['id']}" for i in result["items"]
                    if i["document"] and i["key"] != "form")
    result["submit_url"] = f"/requests/new?form={form.code}" + (f"&docs={docs}" if docs else "")
    result["goal"] = goal_summary(goal, form)
    result["profile_complete"] = g.user.profile_complete

    if g.user.checklist_goal != goal_key:  # remember the goal for the next visit
        g.user.checklist_goal = goal_key
        db.session.commit()
    return jsonify(result), 200


@bp.put("/<goal_key>/items/<item_key>")
@login_required_api
def pick_document(goal_key, item_key):
    goal = GOALS_BY_KEY.get(goal_key)
    form = _forms().get(goal["form"]) if goal else None
    if form is None or item_key not in {i["key"] for i in goal_items(form)}:
        return error(_("Unknown goal or document."), 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "document_id" not in data:
        return error(_('Send {"document_id": "..."} or {"document_id": null}.'), 400)
    doc_id = data["document_id"]
    if doc_id is not None:
        try:
            owned = (isinstance(doc_id, str)
                     and Document.query.filter_by(id=uuid.UUID(doc_id), user_id=g.user.id).count() == 1)
        except ValueError:
            owned = False
        if not owned:
            return error(_("Document not found."), 404)

    choices = dict(g.user.checklist_choices or {})
    picked = dict(choices.get(goal_key, {}))
    if doc_id is None:
        picked.pop(item_key, None)
    else:
        picked[item_key] = doc_id
    choices[goal_key] = picked
    g.user.checklist_choices = choices
    flag_modified(g.user, "checklist_choices")
    db.session.commit()
    return get_checklist(goal_key)

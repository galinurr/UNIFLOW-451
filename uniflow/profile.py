"""User profile and onboarding API.

The profile shows account data, document statistics and (US8) a summary of
the user's requests with their statuses.
"""
import re

from flask import Blueprint, g, jsonify, request
from sqlalchemy import and_, func
from werkzeug.security import check_password_hash, generate_password_hash

from l10n import N_, _

from .auth import MAX_PASSWORD, MIN_PASSWORD, login_required_api
from .documents import brief
from .errors import error
from .extensions import db
from .models import Document, DocumentStatus
from .submissions import requests_summary
from .verification import now_utc

bp = Blueprint("profile", __name__, url_prefix="/api")


def document_stats(user_id):
    total, processed, failed, reviewed, needs_review = db.session.query(
        func.count(Document.id),
        func.count(Document.id).filter(Document.status == DocumentStatus.processed),
        func.count(Document.id).filter(Document.status == DocumentStatus.failed),
        func.count(Document.id).filter(Document.reviewed_at.isnot(None)),
        func.count(Document.id).filter(and_(Document.status == DocumentStatus.processed,
                                            Document.reviewed_at.is_(None))),
    ).filter(Document.user_id == user_id).one()
    return {"total": total, "processed": processed, "failed": failed,
            "reviewed": reviewed, "needs_review": needs_review}


@bp.get("/profile")
@login_required_api
def get_profile():
    recent = (Document.query.filter_by(user_id=g.user.id)
              .order_by(Document.uploaded_at.desc()).limit(5).all())
    return jsonify({
        "user": g.user.to_dict(),
        "stats": document_stats(g.user.id),
        "recent_documents": [brief(d) for d in recent],
        "requests": requests_summary(g.user.id),  # US8
    }), 200


# Faculties of the university, offered as suggestions on the profile page.
FACULTIES = [
    "Faculty of Engineering and Natural Sciences",
    "Business School",
    "Faculty of Law and Social Sciences",
    "Faculty of Education and Humanities",
]


def _clean_text(value, label, max_len=120):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(_("%(field)s must be text.", field=_(label)))
    value = re.sub(r"\s+", " ", value.strip())
    if len(value) > max_len:
        raise ValueError(_("%(field)s must be at most %(num)s characters.", field=_(label), num=max_len))
    return value or None


def _clean_student_id(value):
    value = _clean_text(None if value is None else str(value), N_("Student ID"), 20)
    if value is None:
        return None
    digits = re.sub(r"\s", "", value)
    if not re.fullmatch(r"\d{6,12}", digits):
        raise ValueError(_("Student ID must contain 6 to 12 digits."))
    return digits


def _clean_year(value):
    if value in (None, ""):
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        raise ValueError(_("Year of study must be a number from 1 to 7.")) from None
    if not 1 <= year <= 7:
        raise ValueError(_("Year of study must be a number from 1 to 7."))
    return year


def _clean_phone(value):
    value = _clean_text(value, N_("Phone"), 30)
    if value is None:
        return None
    if not re.fullmatch(r"\+?[\d\s()\-]+", value) or not 10 <= len(re.sub(r"\D", "", value)) <= 15:
        raise ValueError(_("Enter the full phone number, e.g. +7 701 123 45 67."))
    return value


PROFILE_CLEANERS = {
    "student_id": _clean_student_id,
    "faculty": lambda v: _clean_text(v, N_("Faculty")),
    "program": lambda v: _clean_text(v, N_("Program")),
    "year_of_study": _clean_year,
    "phone": _clean_phone,
}


@bp.patch("/profile")
@login_required_api
def update_profile():
    """Update the full name and / or the student profile. Unknown keys
    (email, role ...) are ignored; an empty value clears a profile field."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not ({"full_name"} | set(PROFILE_CLEANERS)) & set(data):
        return error(_('Send {"full_name": "..."} and / or profile fields '
                     "(student_id, faculty, program, year_of_study, phone)."), 400)
    if g.user.is_staff_member:
        # Staff and admins have no academic record: only the name and a contact phone.
        academic = sorted(set(data) & (set(PROFILE_CLEANERS) - {"phone"}))
        if academic:
            return error(_("Staff profiles have no student fields: %(fields)s.", fields=", ".join(academic)), 400)
    changes = {}
    if "full_name" in data:
        raw = data.get("full_name")
        name = re.sub(r"\s+", " ", raw.strip()) if isinstance(raw, str) else ""
        if len(name) < 2 or len(name) > 120:
            return error(_("Full name must be between 2 and 120 characters."), 400)
        changes["full_name"] = name
    for field, clean in PROFILE_CLEANERS.items():
        if field in data:
            try:
                changes[field] = clean(data[field])
            except ValueError as exc:
                return error(str(exc), 400)
    for field, value in changes.items():
        setattr(g.user, field, value)
    db.session.commit()
    return jsonify({"message": _("Profile updated."), "user": g.user.to_dict()}), 200


@bp.get("/profile/options")
@login_required_api
def profile_options():
    return jsonify({"faculties": FACULTIES}), 200


@bp.post("/profile/password")
@login_required_api
def change_password():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    current = data.get("current_password") if isinstance(data.get("current_password"), str) else ""
    new = data.get("new_password") if isinstance(data.get("new_password"), str) else ""
    if not current or not new:
        return error(_("Enter your current and new password."), 400)
    if not check_password_hash(g.user.password_hash, current):
        return error(_("Current password is incorrect."), 400)
    if len(new) < MIN_PASSWORD:
        return error(_("Password must be at least %(num)s characters long.", num=MIN_PASSWORD), 400)
    if len(new) > MAX_PASSWORD:
        return error(_("Password must be at most %(num)s characters long.", num=MAX_PASSWORD), 400)
    if new == current:
        return error(_("The new password must be different from the current one."), 400)
    g.user.password_hash = generate_password_hash(new)
    g.user.must_change_password = False
    db.session.commit()
    return jsonify({"message": _("Password changed.")}), 200


@bp.post("/onboarding/complete")
@login_required_api
def complete_onboarding():
    if g.user.onboarded_at is None:
        g.user.onboarded_at = now_utc()
        db.session.commit()
    return jsonify({"onboarded": True, "next": "/app"}), 200

"""Administrator page "Team": staff and administrator accounts.

A staff member with an office sees only the requests routed to that office.
The Advising Desk (office DESK) sees every request, decides on its own ones and
forwards the ones that were routed to the wrong office. A staff member without an
office sees nothing.

The administrator creates staff and administrator accounts, moves people between
offices, edits their name, position and email, resets a password (the person must
then choose their own) and deactivates an account when someone leaves: a deactivated
account cannot log in, its open session ends, it gets no notifications, and the
requests it was handling go back to the office queue. Accounts are not deleted, so
the history of decisions keeps the name of the person who made them.

The account helpers below (set_temporary_password, set_active, validated_email) are
shared with the student administration (uniflow/students.py)."""
import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from werkzeug.security import generate_password_hash

from l10n import _

from .auth import MAX_PASSWORD, MIN_PASSWORD
from .extensions import db
from .models import Department, Request, User, UserRole
from .notifications import OPEN_STATUSES
from .verification import now_utc
from .workflows import workspace_roles

bp = Blueprint("staff", __name__)
admin_only = workspace_roles(UserRole.admin)

NO_OFFICE = ""   # form value for "no office": the person sees no requests
TEAM_ROLES = (UserRole.staff, UserRole.admin)
EMAIL_FORM_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


class AccountError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Account helpers (also used by uniflow/students.py)
# ---------------------------------------------------------------------------
def clean_name(value):
    name = re.sub(r"\s+", " ", (value or "").strip())
    if not 2 <= len(name) <= 120:
        raise AccountError(_("Enter a name of 2 to 120 characters."))
    return name


def validated_email(value, person=None):
    """A free, well-formed, lower-case email (the person's own current email is allowed)."""
    email = (value or "").strip().lower()
    if len(email) > 254 or not EMAIL_FORM_RE.fullmatch(email):
        raise AccountError(_("Enter a valid email address."))
    taken = User.query.filter(User.email == email).first()
    if taken is not None and (person is None or taken.id != person.id):
        raise AccountError(_("An account with this email already exists."))
    return email


def validated_password(value):
    if not MIN_PASSWORD <= len(value or "") <= MAX_PASSWORD:
        raise AccountError(_("Set a password of %(min)s to %(max)s characters.", min=MIN_PASSWORD, max=MAX_PASSWORD))
    return value


def set_temporary_password(person, password):
    """The administrator chose this password: the person must replace it at the next login."""
    person.password_hash = generate_password_hash(validated_password(password))
    person.must_change_password = True


def active_admins():
    return User.query.filter_by(role=UserRole.admin, is_active=True).count()


def set_active(actor, person, active):
    """Deactivate or reactivate an account. Caller commits."""
    if active == person.is_active:
        raise AccountError(_("The account is already active.") if active else _("The account is already deactivated."))
    if not active:
        if person.id == actor.id:
            raise AccountError(_("You cannot deactivate your own account."))
        if person.role == UserRole.admin and active_admins() <= 1:
            raise AccountError(_("This is the last active administrator. Add another administrator first."))
        release_open_requests(person)
    person.is_active = active


def release_open_requests(person):
    """Requests this person was handling go back to their office's queue. Caller commits."""
    return (Request.query.filter(Request.assigned_to_id == person.id, Request.status.in_(OPEN_STATUSES))
            .update({"assigned_to_id": None}, synchronize_session=False))


def move_to_office(person, department):
    """Put a staff member in an office (None = no office). The old office keeps its requests:
    whatever this person handled there goes back to its queue. Used by the Team page and by
    `flask staff-office`. Caller commits. Returns the number of released requests."""
    new_id = department.id if department else None
    released = release_open_requests(person) if person.department_id != new_id else 0
    person.department_id = new_id
    return released


def department_from_form(value):
    """(ok, department or None). An empty value means no office."""
    if (value or "") == NO_OFFICE:
        return True, None
    dep = Department.query.filter_by(code=value).first()
    return dep is not None, dep


def get_member(member_id):
    person = db.get_or_404(User, member_id)
    if person.role not in TEAM_ROLES:
        abort(404)
    return person


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@bp.get("/admin/staff")
@admin_only
def staff_list():
    people = (User.query.filter(User.role.in_(TEAM_ROLES)).options(joinedload(User.department))
              .order_by(User.is_active.desc(), User.role.desc(), User.full_name, User.email).all())
    open_by_person = dict(db.session.query(Request.assigned_to_id, func.count(Request.id))
                          .filter(Request.assigned_to_id.isnot(None), Request.status.in_(OPEN_STATUSES))
                          .group_by(Request.assigned_to_id).all())
    return render_template("staff.html", user=g.user, active="staff", people=people, open_by_person=open_by_person,
                           departments=Department.query.order_by(Department.name).all())


@bp.post("/admin/staff/<uuid:staff_id>/department")
@admin_only
def set_department(staff_id):
    person = get_member(staff_id)
    if person.role != UserRole.staff:
        flash(_("Only staff accounts belong to an office."))
        return redirect(url_for(".staff_list"))
    ok, dep = department_from_form(request.form.get("department"))
    if not ok:
        flash(_("Choose an existing office."))
        return redirect(url_for(".staff_list"))
    move_to_office(person, dep)
    db.session.commit()
    flash(_("%(name)s now works in: %(office)s.", name=person.full_name,
            office=_(dep.name) if dep else _("no office (sees no requests)")))
    return redirect(url_for(".staff_list"))


@bp.post("/admin/staff/new")
@admin_only
def add_staff():
    role = UserRole.admin if request.form.get("role") == "admin" else UserRole.staff
    ok, dep = department_from_form(request.form.get("department"))
    try:
        full_name = clean_name(request.form.get("full_name"))
        email = validated_email(request.form.get("email"))
        password = validated_password(request.form.get("password") or "")
        title = re.sub(r"\s+", " ", (request.form.get("job_title") or "").strip())[:120] or None
        if not ok:
            raise AccountError(_("Choose an existing office."))
    except AccountError as exc:
        flash(str(exc))
        return redirect(url_for(".staff_list"))
    now = now_utc()
    person = User(full_name=full_name, email=email, role=role, job_title=title,
                  password_hash=generate_password_hash(password),
                  department_id=dep.id if dep and role == UserRole.staff else None,
                  email_verified_at=now, onboarded_at=now, must_change_password=True)
    db.session.add(person)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(_("An account with this email already exists."))
        return redirect(url_for(".staff_list"))
    flash((_("Administrator account %(email)s created.", email=email) if role == UserRole.admin
           else _("Staff account %(email)s created.", email=email)) + " " +
          _("Share the initial password securely: the person chooses their own password at the first login."))
    return redirect(url_for(".staff_list"))


@bp.post("/admin/staff/<uuid:staff_id>/edit")
@admin_only
def edit_member(staff_id):
    person = get_member(staff_id)
    try:
        person.full_name = clean_name(request.form.get("full_name"))
        person.email = validated_email(request.form.get("email"), person)
        person.job_title = re.sub(r"\s+", " ", (request.form.get("job_title") or "").strip())[:120] or None
        db.session.commit()
        flash(_("Saved %(name)s.", name=person.full_name))
    except AccountError as exc:
        db.session.rollback()
        flash(str(exc))
    except IntegrityError:
        db.session.rollback()
        flash(_("An account with this email already exists."))
    return redirect(url_for(".staff_list"))


@bp.post("/admin/staff/<uuid:staff_id>/password")
@admin_only
def reset_password(staff_id):
    person = get_member(staff_id)
    try:
        set_temporary_password(person, request.form.get("password") or "")
        db.session.commit()
        flash(_("New temporary password set for %(email)s. %(name)s chooses their own at the next login.",
                email=person.email, name=person.full_name))
    except AccountError as exc:
        flash(str(exc))
    return redirect(url_for(".staff_list"))


@bp.post("/admin/staff/<uuid:staff_id>/active")
@admin_only
def toggle_active(staff_id):
    person = get_member(staff_id)
    active = request.form.get("active") == "1"
    try:
        set_active(g.user, person, active)
        db.session.commit()
        flash(_("%(name)s was reactivated.", name=person.full_name) if active else
              _("%(name)s was deactivated. Their open requests went back to the office queue.", name=person.full_name))
    except AccountError as exc:
        db.session.rollback()
        flash(str(exc))
    return redirect(url_for(".staff_list"))

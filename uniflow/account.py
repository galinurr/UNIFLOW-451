"""Profile of staff members and administrators (/profile for these roles).

The page answers the three questions an office worker has: who am I in UniFlow (name,
office, position, contact phone, password), what can I do here (capabilities of the role),
and what is on my plate (my requests, my office, my recent decisions). Administrators also
get a short health check of the whole system (offices without staff, overdue requests,
accounts that still use a password the administrator gave them).

Students and applicants keep their own profile page (templates/profile.html)."""
import re
import secrets
from datetime import timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

from l10n import N_, _

from .auth import MAX_PASSWORD, MIN_PASSWORD
from .deadlines import today
from .extensions import db
from .models import Department, Request, RequestStatus, RequestStatusChange, User, UserRole
from .notifications import FINAL_STATUSES, OPEN_STATUSES, can_view, is_advising_desk
from .profile import _clean_phone
from .submissions import STATUS_LABELS
from .verification import now_utc
from .workflows import workspace_roles

bp = Blueprint("account", __name__)
staff_or_admin = workspace_roles(UserRole.staff, UserRole.admin)

RECENT_DAYS = 30

# What each role can do in UniFlow, shown on the profile. Keep in sync with
# notifications.can_view / can_process and the admin pages.
CAPABILITIES = {
    "office": [
        N_("See every request routed to your office, the most urgent first."),
        N_("Take a request (“Take it”) so colleagues know who handles it; give it back when needed."),
        N_("Start a review, ask the student for information, approve or reject with a reason."),
        N_("Open the completed form, the form check and the student's attached files."),
        N_("Send a request that is not for your office back to the Advising Desk."),
        N_("Get notified about new, forwarded, answered and overdue requests."),
    ],
    "desk": [
        N_("Decide on the Advising Desk's own requests (certificates of study, ID duplicates) "
        "and on requests that could not be routed."),
        N_("Cover the offices that have nobody in UniFlow yet: their requests are yours until a colleague joins."),
        N_("See the requests of every office (read-only) to answer students who come to the desk."),
        N_("Forward a wrongly routed request to the responsible office."),
        N_("Remind an office about a request (once a day per request)."),
        N_("Look up a student: contact email, faculty, program and the status of their requests."),
    ],
    "desk_limits": [
        N_("You do not decide on other offices' requests and do not open their files."),
        N_("You do not see students' private uploads or phone numbers outside your own requests."),
    ],
    "admin": [
        N_("Everything an office can do, for every office."),
        N_("Manage the team: add staff and administrators, change offices, reset passwords, deactivate accounts."),
        N_("Manage students and applicants: create accounts with faculty and program, edit profiles, "
        "reset passwords, enrol an admitted applicant as a student."),
        N_("Edit the routing rules that send requests to offices."),
        N_("Watch document analytics and export them as CSV."),
    ],
}


def ensure_token():
    """The CSRF token used by every staff/admin form (see workflows.workspace_roles)."""
    if "workflow_token" not in session:
        session["workflow_token"] = secrets.token_urlsafe(32)


def _since():
    return now_utc() - timedelta(days=RECENT_DAYS)


def office_numbers(department_id=None):
    """Open / overdue / waiting / finished-in-30-days for one office (None = every office)."""
    on = today()
    q = db.session.query(Request)
    if department_id is not None:
        q = q.filter(Request.department_id == department_id)
    return {
        "open": q.filter(Request.status.in_(OPEN_STATUSES)).count(),
        "overdue": q.filter(Request.status.in_((RequestStatus.submitted, RequestStatus.in_review)),
                            Request.due_date < on).count(),
        "waiting": q.filter(Request.status == RequestStatus.needs_info).count(),
        "finished": q.filter(Request.status.in_(FINAL_STATUSES), Request.updated_at >= _since()).count(),
        "unassigned": q.filter(Request.status.in_(OPEN_STATUSES), Request.assigned_to_id.is_(None)).count(),
    }


def my_numbers(user):
    decisions = dict(db.session.query(RequestStatusChange.new_status, func.count(RequestStatusChange.id))
                     .filter(RequestStatusChange.changed_by == user.id, RequestStatusChange.event == "status",
                             RequestStatusChange.old_status.isnot(None),
                             RequestStatusChange.created_at >= _since())
                     .group_by(RequestStatusChange.new_status).all())
    forwarded = (RequestStatusChange.query
                 .filter(RequestStatusChange.changed_by == user.id, RequestStatusChange.event == "forwarded",
                         RequestStatusChange.created_at >= _since()).count())
    handling = (Request.query.filter(Request.assigned_to_id == user.id, Request.status.in_(OPEN_STATUSES))
                .order_by(func.coalesce(Request.due_date, Request.reply_by).asc().nullslast()).all())
    return {
        "handling": handling,
        "approved": decisions.get(RequestStatus.approved, 0),
        "rejected": decisions.get(RequestStatus.rejected, 0),
        "needs_info": decisions.get(RequestStatus.needs_info, 0),
        "in_review": decisions.get(RequestStatus.in_review, 0),
        "forwarded": forwarded,
    }


def recent_activity(user, limit=8):
    rows = (db.session.query(RequestStatusChange, Request)
            .join(Request, Request.id == RequestStatusChange.request_id)
            .filter(RequestStatusChange.changed_by == user.id)
            .order_by(RequestStatusChange.id.desc()).limit(limit).all())
    return [(change, req, can_view(user, req)) for change, req in rows]


def system_health():
    """Administrator overview: people per role, offices without staff, overdue requests."""
    by_role = dict(db.session.query(User.role, func.count(User.id))
                   .filter(User.is_active.is_(True)).group_by(User.role).all())
    staff_per_office = dict(db.session.query(User.department_id, func.count(User.id))
                            .filter(User.role == UserRole.staff, User.is_active.is_(True))
                            .group_by(User.department_id).all())
    offices = Department.query.order_by(Department.name).all()
    return {
        "students": by_role.get(UserRole.student, 0),
        "applicants": by_role.get(UserRole.applicant, 0),
        "staff": by_role.get(UserRole.staff, 0),
        "admins": by_role.get(UserRole.admin, 0),
        "deactivated": User.query.filter(User.is_active.is_(False)).count(),
        "staff_without_office": staff_per_office.get(None, 0),
        "must_change": User.query.filter(User.must_change_password.is_(True), User.is_active.is_(True)).count(),
        "offices": [(d, staff_per_office.get(d.id, 0)) for d in offices],
        "empty_offices": [d for d in offices if not staff_per_office.get(d.id)],
        "requests": office_numbers(None),
    }


def account_page():
    """GET /profile for staff and administrators (called from pages.profile)."""
    user = g.user
    ensure_token()
    desk = user.role == UserRole.staff and is_advising_desk(user)
    office = office_numbers(user.department_id) if user.role == UserRole.staff and user.department_id else None
    colleagues = []
    if user.role == UserRole.staff and user.department_id:
        colleagues = (User.query.filter(User.role == UserRole.staff, User.department_id == user.department_id,
                                        User.is_active.is_(True), User.id != user.id)
                      .order_by(User.full_name).all())
    return render_template(
        "account.html", user=user, active="profile", desk=desk, office=office,
        everywhere=office_numbers(None) if desk else None,
        mine=my_numbers(user), activity=recent_activity(user), colleagues=colleagues,
        health=system_health() if user.role == UserRole.admin else None,
        capabilities=CAPABILITIES, labels=STATUS_LABELS, recent_days=RECENT_DAYS,
        must_change=user.must_change_password or request.args.get("must") == "password")


@bp.post("/profile/details")
@staff_or_admin
def update_details():
    user = g.user
    name = re.sub(r"\s+", " ", (request.form.get("full_name") or "").strip())
    title = re.sub(r"\s+", " ", (request.form.get("job_title") or "").strip())
    if not 2 <= len(name) <= 120:
        flash(_("Full name must be between 2 and 120 characters."), "error")
    elif len(title) > 120:
        flash(_("The position must be at most 120 characters."), "error")
    else:
        try:
            phone = _clean_phone(request.form.get("phone"))
        except ValueError as exc:
            flash(str(exc), "error")
        else:
            user.full_name, user.job_title, user.phone = name, title or None, phone
            db.session.commit()
            flash(_("Your details were saved."), "ok")
    return redirect(url_for("pages.profile"))


@bp.post("/profile/password")
@staff_or_admin
def update_password():
    user = g.user
    current = request.form.get("current_password") or ""
    new = request.form.get("new_password") or ""
    confirm = request.form.get("confirm_password") or ""
    if not check_password_hash(user.password_hash, current):
        flash(_("Current password is incorrect."), "error")
    elif len(new) < MIN_PASSWORD or len(new) > MAX_PASSWORD:
        flash(_("The new password must be %(min)s to %(max)s characters long.", min=MIN_PASSWORD, max=MAX_PASSWORD), "error")
    elif new != confirm:
        flash(_("The new passwords do not match."), "error")
    elif new == current:
        flash(_("The new password must be different from the current one."), "error")
    else:
        user.password_hash = generate_password_hash(new)
        user.must_change_password = False
        db.session.commit()
        flash(_("Password changed."), "ok")
        return redirect(url_for("pages.profile"))
    return redirect(url_for("pages.profile", must="password") if user.must_change_password
                    else url_for("pages.profile"))

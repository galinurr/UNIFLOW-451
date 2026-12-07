"""Student lookup for the Advising Desk (and administrators): /staff/students.

The desk answers students who walk in or write: "where is my request?", "which office
handles this?". For that it needs to find the student and see the status of their
requests — not their private uploads, phone number or the files of other offices.
So this directory shows: name, university email, role, student ID, faculty, program,
year of study and the list of requests (number, form, office, status, deadline, handler).
Everything else stays with the office handling a request and with administrators."""
from flask import Blueprint, abort, g, render_template, request
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from .deadlines import due_info, today
from .extensions import db
from .models import Request, User, UserRole
from .notifications import OPEN_STATUSES, is_advising_desk
from .submissions import STATUS_LABELS
from .workflows import workspace_roles

bp = Blueprint("support", __name__)
LIST_ROLES = (UserRole.student, UserRole.applicant)


def desk_or_admin(view):
    guarded = workspace_roles(UserRole.staff, UserRole.admin)

    def check(*args, **kwargs):
        if not is_advising_desk(g.user):     # admins and Advising Desk staff
            abort(403)
        return view(*args, **kwargs)
    check.__name__ = view.__name__
    check.__doc__ = view.__doc__
    return guarded(check)


@bp.get("/staff/students")
@desk_or_admin
def directory():
    q = " ".join((request.args.get("q") or "").split())[:80]
    role = request.args.get("role", "")
    open_counts = (db.session.query(Request.user_id.label("user_id"), func.count(Request.id).label("open"))
                   .filter(Request.status.in_(OPEN_STATUSES)).group_by(Request.user_id).subquery())
    query = (db.session.query(User, func.coalesce(open_counts.c.open, 0))
             .outerjoin(open_counts, open_counts.c.user_id == User.id)
             .filter(User.role.in_(LIST_ROLES)))
    if role in ("student", "applicant"):
        query = query.filter(User.role == UserRole(role))
    if q:
        term = f"%{q}%"
        query = query.filter(or_(User.full_name.ilike(term), User.email.ilike(term), User.student_id.ilike(term)))
    page = query.order_by(User.full_name, User.email).paginate(per_page=25, error_out=False)
    return render_template("directory.html", user=g.user, active="directory", page=page, q=q, role=role)


@bp.get("/staff/students/<uuid:person_id>")
@desk_or_admin
def person(person_id):
    person = db.get_or_404(User, person_id)
    if person.role not in LIST_ROLES:
        abort(404)
    requests = (Request.query.filter_by(user_id=person.id)
                .options(joinedload(Request.department), joinedload(Request.assignee))
                .order_by(Request.submitted_at.desc(), Request.number.desc()).all())
    on = today()
    rows = [(r, due_info(r.due_date, on), due_info(r.reply_by, on)) for r in requests]
    return render_template("directory_person.html", user=g.user, active="directory", person=person,
                           rows=rows, labels=STATUS_LABELS)

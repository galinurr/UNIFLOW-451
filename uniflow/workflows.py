"""Staff inbox and administrator routing configuration.

Staff work for one office (users.department_id) and see only the requests
routed to it. The Advising Desk (office DESK) sees every request, like admins,
and forwards it to the responsible office; other offices can send a request
that is not theirs back to the Advising Desk. Staff without an office see nothing."""
import secrets
from functools import wraps

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from l10n import N_, _, ngettext

from .auth import login_required_page
from .deadlines import due_info, today
from .extensions import db
from .knowledge import active_forms, routing_conflicts, seed_routing_rules
from .knowledge_data import CATEGORIES
from .models import (STUDENT_DEAN, STUDENT_DEAN_LABEL, Department, Request, RequestStatus, RoutingRule, UniversityForm,
                     User, UserRole)
from .notifications import (FINAL_STATUSES, OPEN_STATUSES, TRANSITIONS, StatusChangeError, assign_request, can_process,
                            can_view, change_status, forward_request, forward_targets, is_advising_desk,
                            office_unstaffed, release_request, remind_office, scope_requests)
from .submissions import STATUS_LABELS

bp = Blueprint("workflows", __name__)


def workspace_roles(*roles):
    def decorate(view):
        @wraps(view)
        @login_required_page
        def wrapped(*args, **kwargs):
            if g.user.role not in roles:
                abort(403)
            if request.method == "POST":
                token = session.get("workflow_token", "")
                if not token or token != request.form.get("token"):
                    abort(400)
            elif "workflow_token" not in session:
                session["workflow_token"] = secrets.token_urlsafe(32)
            return view(*args, **kwargs)
        return wrapped
    return decorate


INBOX_VIEWS = {   # tab -> title
    "open": N_("Open"),
    "mine": N_("Handled by me"),
    "overdue": N_("Overdue"),
    "waiting": N_("Waiting for the student"),
    "done": N_("Finished"),
    "all": N_("All"),
}


def _view_filter(query, view, on, user=None):
    if view == "open":
        return query.filter(Request.status.in_(OPEN_STATUSES))
    if view == "mine":
        return query.filter(Request.status.in_(OPEN_STATUSES), Request.assigned_to_id == user.id)
    if view == "overdue":
        return query.filter(Request.status.in_((RequestStatus.submitted, RequestStatus.in_review)),
                            Request.due_date < on)
    if view == "waiting":
        return query.filter(Request.status == RequestStatus.needs_info)
    if view == "done":
        return query.filter(Request.status.in_(FINAL_STATUSES))
    return query


@bp.get("/staff/requests")
@workspace_roles(UserRole.staff, UserRole.admin)
def inbox():
    """Requests of my office: tabs (open / overdue / waiting / finished / all), counters,
    search by number or student, the most urgent first."""
    status = request.args.get("status", "")
    view = request.args.get("view") or ("all" if status else "open")
    if view not in INBOX_VIEWS:
        abort(400)
    department = request.args.get("department", "")
    q = " ".join((request.args.get("q") or "").split())[:80]
    desk = is_advising_desk(g.user)
    on = today()

    base = scope_requests(db.session.query(Request, User.full_name).join(User, User.id == Request.user_id), g.user)
    if department and desk:
        base = base.join(Request.department).filter(Department.code == department)
    if q:
        digits = q.upper().removeprefix("REQ-").lstrip("0")
        conditions = [User.full_name.ilike(f"%{q}%"), User.email.ilike(f"%{q}%"), Request.form_title.ilike(f"%{q}%")]
        if digits.isdigit():
            conditions.append(Request.number == int(digits))
        base = base.filter(or_(*conditions))
    counts = {key: _view_filter(base, key, on, g.user).order_by(None).count() for key in INBOX_VIEWS}

    query = _view_filter(base, view, on, g.user)
    if status:
        if status not in [s.value for s in STATUS_LABELS]:
            abort(400)
        query = query.filter(Request.status == status)
    if view in ("done", "all"):
        order = (Request.submitted_at.desc(), Request.number.desc())
    else:   # the most urgent first: earliest deadline (the office's or the student's), then the oldest
        deadline = func.coalesce(Request.due_date, Request.reply_by)
        order = (deadline.asc().nullslast(), Request.submitted_at.asc())
    page = (query.options(joinedload(Request.department), joinedload(Request.assignee))
            .order_by(*order).paginate(per_page=25, error_out=False))
    rows = [(req, sender, due_info(req.due_date, on), due_info(req.reply_by, on)) for req, sender in page.items]
    return render_template("inbox.html", user=g.user, active="inbox", page=page, rows=rows, labels=STATUS_LABELS,
                           departments=Department.query.order_by(Department.name).all(), views=INBOX_VIEWS,
                           view=view, counts=counts, q=q,
                           department=department if desk else "", status=status, desk=desk)


@bp.route("/staff/requests/<uuid:req_id>", methods=["GET", "POST"])
@workspace_roles(UserRole.staff, UserRole.admin)
def incoming(req_id):
    query = Request.query.filter_by(id=req_id)
    if request.method == "POST":
        req = query.with_for_update().first_or_404()
        if not can_view(g.user, req):
            abort(404)
        action = request.form.get("action") or "status"
        try:
            if action == "forward":
                target = Department.query.filter_by(code=request.form.get("department")).first()
                forward_request(req, target, request.form.get("note"), actor=g.user)
                db.session.commit()
                if not can_view(g.user, req):   # sent away from my office: back to the inbox
                    flash(_("%(number)s was forwarded to the %(office)s.", number=req.display_number, office=_(target.name)))
                    return redirect(url_for(".inbox"))
                flash(_("Forwarded to the %(office)s. The student and the office were notified.", office=_(target.name)))
            elif action == "remind":
                if can_process(g.user, req) or not is_advising_desk(g.user):
                    abort(403)
                sent = remind_office(req, g.user, request.form.get("note"))
                db.session.commit()
                flash(ngettext("The %(office)s was reminded (%(num)d staff member).",
                               "The %(office)s was reminded (%(num)d staff members).", sent, office=_(req.department.name)))
            elif action in ("take", "release"):
                if not can_process(g.user, req):
                    abort(403)
                (assign_request if action == "take" else release_request)(req, g.user)
                db.session.commit()
                flash(_("You handle this request now.") if action == "take" else _("The request is back in the office queue."))
            elif action == "status":
                if not can_process(g.user, req):
                    abort(403)
                change_status(req, request.form.get("status"), request.form.get("note"), actor=g.user)
                db.session.commit()
            else:
                abort(400)
        except StatusChangeError as exc:
            db.session.rollback()
            flash(str(exc))
        return redirect(url_for(".incoming", req_id=req_id))
    req = query.first_or_404()
    if not can_view(g.user, req):
        abort(404)
    can_act = can_process(g.user, req)
    colleagues = []
    if req.department_id is not None:
        colleagues = (User.query.filter_by(role=UserRole.staff, department_id=req.department_id, is_active=True)
                      .order_by(User.full_name).all())
    return render_template("incoming.html", user=g.user, active="inbox", req=req,
                           sender=db.session.get(User, req.user_id), labels=STATUS_LABELS,
                           due=due_info(req.due_date), reply_by=due_info(req.reply_by),
                           processing_days=req.form.processing_days if req.form else None,
                           transitions=TRANSITIONS[req.status] if can_act else set(),
                           departments=forward_targets(g.user, req), desk=is_advising_desk(g.user),
                           can_act=can_act, read_only=not can_act, colleagues=colleagues,
                           covering=(can_act and g.user.role == UserRole.staff
                                     and req.department_id not in (None, g.user.department_id)
                                     and office_unstaffed(req.department_id)),
                           open_request=req.status in OPEN_STATUSES,
                           event_labels={"reply": N_("Student answered"), "forwarded": N_("Forwarded")})


@bp.get("/admin/workflows")
@workspace_roles(UserRole.admin)
def workflows():
    rules = RoutingRule.query.options(joinedload(RoutingRule.department)).order_by(
        RoutingRule.priority, RoutingRule.id).all()
    return render_template("workflows.html", user=g.user, active="workflows", rules=rules,
                           conflicts=routing_conflicts())


@bp.post("/admin/workflows/<int:rule_id>/active")
@workspace_roles(UserRole.admin)
def toggle_rule(rule_id):
    """Switch a rule on or off from the list (e.g. a test rule that overrides a form's office).
    The administrator decided: the seed leaves the rule as it is from now on."""
    rule = db.get_or_404(RoutingRule, rule_id)
    rule.is_active = request.form.get("active") == "1"
    rule.customized = True
    db.session.commit()
    flash(_("Rule “%(name)s” is active.", name=rule.name) if rule.is_active else
          _("Rule “%(name)s” is switched off.", name=rule.name))
    return redirect(url_for(".workflows"))


@bp.post("/admin/workflows/<int:rule_id>/reset")
@workspace_roles(UserRole.admin)
def reset_rule(rule_id):
    """Give an edited seed rule back to the seed: it gets the default office and conditions."""
    rule = db.get_or_404(RoutingRule, rule_id)
    if not rule.is_default:
        abort(400)
    rule.customized = False
    seed_routing_rules()
    db.session.commit()
    flash(_("Rule “%(name)s” is back to its default settings.", name=rule.name))
    return redirect(url_for(".workflows"))


def validated_rule(rule, data):
    name = rule.name if rule else data.get("name", "").strip()
    if not name or len(name) > 120:
        raise ValueError(_("Enter a rule name of up to 120 characters."))
    try:
        priority = int(data.get("priority", ""))
        if not 0 <= priority <= 2147483647:
            raise ValueError
    except ValueError:
        raise ValueError(_("Enter a priority between 0 and 2147483647.")) from None
    to_dean = data.get("department") == STUDENT_DEAN
    department = None if to_dean else Department.query.filter_by(code=data.get("department")).first()
    if department is None and not to_dean:
        raise ValueError(_("Choose an existing department."))
    code = data.get("form_code") or None
    category = data.get("category") or None
    if code and not UniversityForm.query.filter_by(code=code, is_active=True).first():
        raise ValueError(_("Choose an active form."))
    if category and category not in CATEGORIES:
        raise ValueError(_("Choose an existing category."))
    keywords = [word.strip() for word in data.get("keywords", "").split(",") if word.strip()]
    if not (code or category or keywords):
        raise ValueError(_("Choose a form, a category, or enter a keyword."))
    return dict(name=name, department=department, to_student_dean=to_dean, priority=priority, form_code=code,
                category=category, keywords=keywords, is_active=data.get("active") == "on")


@bp.route("/admin/workflows/new", methods=["GET", "POST"])
@bp.route("/admin/workflows/<int:rule_id>", methods=["GET", "POST"])
@workspace_roles(UserRole.admin)
def edit_rule(rule_id=None):
    rule = db.get_or_404(RoutingRule, rule_id) if rule_id is not None else None
    values = rule.as_rule() if rule else dict(priority=100, active=True)
    values["keywords"] = ", ".join(values.get("keywords", []))
    message = None
    if request.method == "POST":
        values.update(request.form.to_dict())
        values["active"] = request.form.get("active") == "on"
        try:
            fields = validated_rule(rule, request.form)
            if rule is None:
                rule = RoutingRule(**fields)
                db.session.add(rule)
            else:
                for key, value in fields.items():
                    setattr(rule, key, value)
            rule.customized = True   # saved by an administrator: `flask seed` keeps it as it is
            db.session.commit()
            return redirect(url_for(".workflows"))
        except ValueError as exc:
            message = str(exc)
        except IntegrityError:
            db.session.rollback()
            message = _("A rule with this name already exists.")
    return render_template("workflow_edit.html", user=g.user, active="workflows", editing=rule_id is not None,
                           values=values, message=message, forms=active_forms(), categories=CATEGORIES,
                           departments=Department.query.order_by(Department.name).all(),
                           student_dean=STUDENT_DEAN, student_dean_label=STUDENT_DEAN_LABEL), 400 if message else 200

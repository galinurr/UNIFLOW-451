"""US10 Receive Notification.

Every status change of a request is written to request_status_changes and
creates a notification for the student: in the app (bell in the sidebar,
/notifications page) and by email. A failed email never blocks the change.
"needs_info" is marked as *action required*.

    GET  /api/notifications                  latest notifications + unread count
    GET  /api/notifications/unread-count     for the bell badge
    POST /api/notifications/<id>/read        mark one as read
    POST /api/notifications/read-all         mark all as read
    PATCH /api/staff/requests/<id>/status    staff/admin: {"status", "note"}

A status can also be changed with
`flask request-status REQ-000001 in_review --note "..."`.

Closing the loop of "needs_info" (US16): the student answers from My requests
(record_reply). The request goes back to "in_review" and the office is notified.
Staff see only their own office (can_process). The Advising Desk (office DESK)
and admins see everything and can forward a request to any office; other offices
can send a wrongly routed request back to the Advising Desk (forward_targets).
Staff without an office see nothing until an administrator assigns them.

Deadlines (uniflow/deadlines.py): the office answers by requests.due_date; while
it waits for the student (needs_info) the student answers by requests.reply_by.
`flask deadlines` (run it once a day) reminds the student one working day before
reply_by and tells the office about overdue requests. The student can withdraw
an open request (withdraw_request); the office is told.
"""
import uuid

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import false

from l10n import DEFAULT, N_, _, force_locale

from .auth import login_required_api
from .errors import error
from .extensions import db
from .deadlines import AFTER_REPLY_DAYS, FORWARD_MIN_DAYS, REPLY_DAYS, add_working_days, fmt, today, \
    working_days_between
from .mailer import send_mail
from .models import Department, Notification, Request, RequestStatus, RequestStatusChange, User, UserRole
from .verification import now_utc

bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")
staff_bp = Blueprint("staff_requests", __name__, url_prefix="/api/staff/requests")

MAX_LIST = 50
MAX_NOTE = 1000

# allowed status changes by the office; approved / rejected / withdrawn are final.
# "withdrawn" is set only by the student (withdraw_request).
OPEN_STATUSES = (RequestStatus.submitted, RequestStatus.in_review, RequestStatus.needs_info)
FINAL_STATUSES = (RequestStatus.approved, RequestStatus.rejected, RequestStatus.withdrawn)
TRANSITIONS = {
    RequestStatus.submitted: {RequestStatus.in_review, RequestStatus.needs_info, RequestStatus.approved,
                              RequestStatus.rejected},
    RequestStatus.in_review: {RequestStatus.needs_info, RequestStatus.approved, RequestStatus.rejected},
    RequestStatus.needs_info: {RequestStatus.in_review, RequestStatus.approved, RequestStatus.rejected},
    RequestStatus.approved: set(),
    RequestStatus.rejected: set(),
    RequestStatus.withdrawn: set(),
}

# (title, first sentence) of the notification to the student; %(number)s = REQ-000042
STATUS_TEXT = {
    RequestStatus.in_review: (N_("Request %(number)s is being reviewed"), N_("The office has started working on your request.")),
    RequestStatus.needs_info: (N_("Request %(number)s needs your action"), N_("The office needs more information from you.")),
    RequestStatus.approved: (N_("Request %(number)s was approved"), N_("Your request was approved.")),
    RequestStatus.rejected: (N_("Request %(number)s was rejected"), N_("Your request was rejected.")),
}


class StatusChangeError(ValueError):
    pass


def _office(req):
    """The office name in the current language (call it inside the recipient's language)."""
    return _(req.department.name) if req.department else _("the university")


def _text(value):
    return value() if callable(value) else value


def notify(user, req, kind, title, body, action_required=False):
    """Create an in-app notification and try to email it. Caller commits.
    `title` and `body` are best given as functions (lambda: _("...")): they are then written in
    the recipient's language (users.language), whoever triggered the notification."""
    with force_locale(getattr(user, "language", None) or DEFAULT):
        title, body = _text(title), _text(body)
        where = _("Incoming requests") if user.role in (UserRole.staff, UserRole.admin) else _("My requests")
        subject = _("UniFlow: %(title)s", title=title)
        mail = (_("Hello, %(name)s!", name=user.full_name) + f"\n\n{body}\n\n"
                + _("Open UniFlow → %(where)s to see the details.", where=where) + "\n")
    note = Notification(user_id=user.id, request_id=req.id if req else None, kind=kind, title=title[:200],
                        body=body, action_required=action_required)
    db.session.add(note)
    try:
        note.emailed = send_mail(user.email, subject, mail) is not False
    except Exception:  # email is best effort: the notification is still in the app
        current_app.logger.exception("Notification email to %s failed", user.email)
    return note


def record_submission(req, user):
    """First history entry + 'submitted' notification (called by US8 submit)."""
    db.session.add(RequestStatusChange(request_id=req.id, old_status=None, new_status=RequestStatus.submitted,
                                       changed_by=user.id))
    from .i18n_text import routing_reason

    def body():
        text = _("Your request %(number)s (“%(form)s”) was submitted and sent to %(office)s",
                 number=req.display_number, form=_(req.form_title), office=_office(req))
        text += (" (" + routing_reason(req.routing_reason) + ")." if req.routing_reason else ".")
        return text + " " + _("You will be notified when its status changes.")
    notify(user, req, "request_submitted", lambda: _("Request %(number)s submitted", number=req.display_number), body)


def change_status(req, new_status, note=None, actor=None):
    """Move a request to a new status, record it and notify the student. Caller commits."""
    if isinstance(new_status, str):
        try:
            new_status = RequestStatus(new_status)
        except ValueError:
            raise StatusChangeError(_("Unknown status “%(status)s”.", status=new_status)) from None
    if new_status == RequestStatus.withdrawn:
        raise StatusChangeError(_("Only the student can withdraw a request."))
    if new_status == req.status:
        raise StatusChangeError(_("The request is already “%(status)s”.", status=new_status.value))
    if new_status not in TRANSITIONS[req.status]:
        raise StatusChangeError(_("A request cannot go from “%(old)s” to “%(new)s”.", old=req.status.value,
                                  new=new_status.value))
    note = (note or "").strip() or None
    if note and len(note) > MAX_NOTE:
        raise StatusChangeError(_("The note is too long (max %(num)s characters).", num=MAX_NOTE))
    if new_status == RequestStatus.needs_info and not note:
        raise StatusChangeError(_("Write what information is needed — the student will see this note."))
    if new_status == RequestStatus.rejected and not note:
        raise StatusChangeError(_("Write why the request is rejected — the student will see this note."))

    old = req.status
    req.status = new_status
    _move_deadlines(req, old, new_status)
    if actor is not None and actor.is_staff_member and req.assigned_to_id is None:
        req.assigned_to_id = actor.id      # whoever decides first handles the request
    db.session.add(RequestStatusChange(request_id=req.id, old_status=old, new_status=new_status, note=note,
                                       changed_by=actor.id if actor else None))
    title, sentence = STATUS_TEXT[new_status]

    def body():
        text = _(sentence) + " " + _("Request %(number)s (“%(form)s”), %(office)s.", number=req.display_number,
                                       form=_(req.form_title), office=_office(req))
        if note:
            text += "\n" + _("Message from the office: %(note)s", note=note)
        if new_status == RequestStatus.needs_info:
            text += "\n" + _("Answer by %(date)s: open the request in UniFlow → My requests and send your answer "
                             "or the missing documents.", date=fmt(req.reply_by))
        return text
    notify(req_owner(req), req, "status_changed", lambda: _(title, number=req.display_number), body,
           action_required=new_status == RequestStatus.needs_info)
    return req


def _move_deadlines(req, old, new):
    """Who has to act next and by when (see the module docstring)."""
    if new in FINAL_STATUSES:
        req.due_date = req.reply_by = None
    elif new == RequestStatus.needs_info:          # the office waits: its clock stops
        req.due_date, req.reply_by = None, add_working_days(today(), REPLY_DAYS)
    elif old == RequestStatus.needs_info:          # the office continues without waiting for the answer
        req.due_date, req.reply_by = add_working_days(today(), AFTER_REPLY_DAYS), None


def req_owner(req):
    return db.session.get(User, req.user_id)


# ---------------------------------------------------------------------------
# Who may process a request (staff belong to an office)
# ---------------------------------------------------------------------------
DESK_CODE = "DESK"


def desk_office():
    return Department.query.filter_by(code=DESK_CODE).first()


def is_advising_desk(user):
    """Admins and staff of the Advising Desk see every request."""
    if user.role == UserRole.admin:
        return True
    return (user.role == UserRole.staff and user.department is not None
            and user.department.code == DESK_CODE)


def office_unstaffed(department_id):
    """No active staff member works in this office yet. Then the Advising Desk covers it:
    it gets the office's notifications (office_staff) and may process its requests."""
    if department_id is None:
        return True
    return db.session.query(User.id).filter_by(role=UserRole.staff, department_id=department_id,
                                               is_active=True).first() is None


def can_view(user, req):
    """Open the request page. Admins and the Advising Desk see every request (the Desk
    to answer students and fix routing); other staff see their own office only."""
    if user.role == UserRole.admin:
        return True
    if user.role != UserRole.staff:
        return False
    if is_advising_desk(user):
        return True
    return user.department_id is not None and req.department_id == user.department_id


def can_process(user, req):
    """Decide on the request: change its status, take it, download its files.
    The Advising Desk processes its own requests, unrouted ones and those of offices that
    have nobody in UniFlow yet; for every other office it is read-only (it can forward the
    request or remind the office, but it does not decide for them and does not open files)."""
    if user.role == UserRole.admin:
        return True
    if user.role != UserRole.staff or user.department_id is None:
        return False
    if req.department_id == user.department_id:
        return True
    if req.assigned_to_id == user.id:
        # the person handling it finishes it (e.g. the Desk took it while the office had nobody);
        # moving to another office or deactivation releases the request (uniflow/staff.py)
        return True
    return is_advising_desk(user) and office_unstaffed(req.department_id)


def scope_requests(query, user):
    """Limit a Request query to what this staff member may see."""
    if is_advising_desk(user):
        return query
    if user.department_id is None:          # no office yet: nothing
        return query.filter(false())
    return query.filter(Request.department_id == user.department_id)


def forward_targets(user, req):
    """Offices this person may send the request to: any office for the Advising
    Desk and admins, only back to the Advising Desk for the other offices."""
    if not can_view(user, req):
        return []
    if is_advising_desk(user):
        offices = Department.query.order_by(Department.name).all()
    elif can_process(user, req):
        desk = desk_office()
        offices = [desk] if desk else []
    else:
        offices = []
    return [d for d in offices if d.id != req.department_id]


def office_members(department_id):
    """Active staff of one office."""
    if department_id is None:
        return []
    return User.query.filter_by(role=UserRole.staff, department_id=department_id, is_active=True).all()


def office_staff(req):
    """Staff who should hear about a request: the office it is routed to,
    or the Advising Desk if that office has nobody in UniFlow yet."""
    people = office_members(req.department_id)
    if not people:
        desk = desk_office()
        if desk is not None:
            people = office_members(desk.id)
    return people


def notify_staff(req, kind, title, body, extra=()):
    seen = set()
    for person in list(extra) + office_staff(req):
        if (person is None or person.id in seen or person.role not in (UserRole.staff, UserRole.admin)
                or not person.is_active):
            continue
        seen.add(person.id)
        notify(person, req, kind, title, body)


def last_info_request(req):
    """The latest "needs_info" entry: who asked and what they asked for."""
    for h in sorted(req.history, key=lambda h: h.id, reverse=True):
        if h.event == "status" and h.new_status == RequestStatus.needs_info:
            return h
    return None


def record_reply(req, student, message, files):
    """The student answers a needs_info request. The request goes back to the
    office (in_review), the answer is kept in the history. Caller commits."""
    if req.status != RequestStatus.needs_info:
        raise StatusChangeError(_("You can answer only when the office has asked for more information."))
    asked = last_info_request(req)
    parts = [message] if message else []
    if files:   # stored in English, shown in each reader's language (uniflow/i18n_text.py)
        parts.append(f"Added {files} file{'s' if files != 1 else ''}.")
    note = " ".join(parts)
    old = req.status
    req.status = RequestStatus.in_review
    req.due_date, req.reply_by = add_working_days(today(), AFTER_REPLY_DAYS), None
    db.session.add(RequestStatusChange(request_id=req.id, old_status=old, new_status=RequestStatus.in_review,
                                       note=note, event="reply", changed_by=student.id))
    from .i18n_text import history_note

    def body():
        text = (_("%(name)s answered request %(number)s (“%(form)s”). It is back in review, please answer by "
                  "%(date)s.", name=student.full_name, number=req.display_number, form=_(req.form_title),
                  date=fmt(req.due_date))
                + "\n" + _("Answer: %(answer)s", answer=history_note(note)))
        if asked and asked.note:
            text += "\n" + _("You asked: %(question)s", question=asked.note)
        return text
    notify_staff(req, "office_reply", lambda: _("Reply to %(number)s", number=req.display_number), body,
                 extra=[asked.author] if asked else ())
    return req


def forward_request(req, department, note=None, actor=None):
    """Staff send a request to another office (the Advising Desk corrects the
    automatic routing; an office returns a request that is not theirs to the
    Advising Desk). The status does not change. Caller commits."""
    if req.status in FINAL_STATUSES:
        raise StatusChangeError(_("A finished request cannot be forwarded."))
    if department is None:
        raise StatusChangeError(_("Choose the office to forward the request to."))
    if department.id == req.department_id:
        raise StatusChangeError(_("The request is already with the %(office)s.", office=_(department.name)))
    note = (note or "").strip() or None
    if note and len(note) > MAX_NOTE:
        raise StatusChangeError(_("The note is too long (max %(num)s characters).", num=MAX_NOTE))
    if actor is not None and department not in forward_targets(actor, req):
        raise StatusChangeError(_("Your office can only send this request back to the Advising Desk."))
    previous = req.department.name if req.department else "the university"   # stored in English
    req.department_id = department.id
    req.department = department
    req.routing_rule_id = None
    req.routing_confidence = None
    req.assigned_to_id = None          # the new office decides who handles it
    req.routing_reason = (f"forwarded by staff" + (f": {note}" if note else ""))[:300]
    if req.due_date is not None:   # the new office gets at least FORWARD_MIN_DAYS working days
        req.due_date = max(req.due_date, add_working_days(today(), FORWARD_MIN_DAYS))
    text = f"Forwarded from {previous} to the {department.name}." + (f" {note}" if note else "")
    db.session.add(RequestStatusChange(request_id=req.id, old_status=req.status, new_status=req.status,
                                       note=text, event="forwarded", changed_by=actor.id if actor else None))
    from .i18n_text import history_note
    notify(req_owner(req), req, "forwarded", lambda: _("Request %(number)s forwarded", number=req.display_number),
           lambda: _("Your request %(number)s (“%(form)s”) was sent to the %(office)s, which is responsible for it. "
                     "You do not need to do anything.", number=req.display_number, form=_(req.form_title),
                     office=_(department.name)))
    notify_staff(req, "office_forwarded", lambda: _("New request %(number)s", number=req.display_number),
                 lambda: _("Request %(number)s (“%(form)s”) was forwarded to your office.", number=req.display_number,
                           form=_(req.form_title)) + " " + history_note(text))
    return req


def withdraw_request(req, student, reason=None):
    """The student takes back an open request. Final; the office is told. Caller commits."""
    if req.status not in OPEN_STATUSES:
        raise StatusChangeError(_("Only an open request can be withdrawn."))
    reason = (reason or "").strip() or None
    old = req.status
    req.status = RequestStatus.withdrawn
    req.due_date = req.reply_by = None
    db.session.add(RequestStatusChange(request_id=req.id, old_status=old, new_status=RequestStatus.withdrawn,
                                       note=reason, changed_by=student.id))
    notify_staff(req, "office_withdrawn", lambda: _("%(number)s withdrawn by the student", number=req.display_number),
                 lambda: _("%(name)s withdrew request %(number)s (“%(form)s”). You do not need to process it.",
                           name=student.full_name, number=req.display_number, form=_(req.form_title))
                 + ("\n" + _("Reason: %(reason)s", reason=reason) if reason else ""))
    return req


# ---------------------------------------------------------------------------
# Inside the office: who handles a request, reminders from the Advising Desk
# ---------------------------------------------------------------------------
def assign_request(req, user):
    """`user` takes the request ("Take it"). Caller checks can_process and commits."""
    if req.status in FINAL_STATUSES:
        raise StatusChangeError(_("A finished request cannot be taken."))
    if req.assigned_to_id == user.id:
        raise StatusChangeError(_("You already handle this request."))
    req.assigned_to_id = user.id
    return req


def release_request(req, user):
    """Give the request back to the office queue. Only its handler or an admin can."""
    if req.assigned_to_id is None:
        raise StatusChangeError(_("Nobody handles this request yet."))
    if req.assigned_to_id != user.id and user.role != UserRole.admin:
        raise StatusChangeError(_("Only the person handling the request can give it back."))
    req.assigned_to_id = None
    return req


def remind_office(req, actor, note=None):
    """The Advising Desk (or an admin) reminds the responsible office about an open request,
    e.g. after a student asked at the desk why nothing happens. Once a day per request.
    Caller commits. Returns the number of people reminded."""
    if req.status not in OPEN_STATUSES:
        raise StatusChangeError(_("Only an open request can be reminded about."))
    note = (note or "").strip() or None
    if note and len(note) > MAX_NOTE:
        raise StatusChangeError(_("The note is too long (max %(num)s characters).", num=MAX_NOTE))
    people = office_members(req.department_id)
    if not people:
        raise StatusChangeError(_("Nobody from this office uses UniFlow yet: process or forward the request yourself."))
    if not _remind_once(req, f"nudge:{today().isoformat()}"):
        raise StatusChangeError(_("The office was already reminded about this request today."))
    if req.assigned_to_id:   # remind the handler first of all; the rest of the office still sees it
        people.sort(key=lambda p: p.id != req.assigned_to_id)
    def body():
        text = _("%(name)s (%(office)s) reminds you about request %(number)s (“%(form)s”).", name=actor.full_name,
                 office=_office_of(actor), number=req.display_number, form=_(req.form_title))
        if req.due_date:
            text += " " + _("It is due %(date)s.", date=fmt(req.due_date))
        return text + ("\n" + _("Note: %(note)s", note=note) if note else "")
    for person in people:
        notify(person, req, "office_nudge", lambda: _("Reminder: %(number)s", number=req.display_number), body)
    return len(people)


def _office_of(user):
    if user.role == UserRole.admin:
        return _("Administrator")
    return _(user.department.name) if user.department else "UniFlow"


# ---------------------------------------------------------------------------
# Deadline reminders (flask deadlines, once a day)
# ---------------------------------------------------------------------------
def _remind_once(req, key):
    """True the first time a reminder `key` is sent for this request."""
    sent = list(req.reminders_sent or [])
    if key in sent:
        return False
    req.reminders_sent = sent + [key]
    return True


def send_deadline_reminders(on=None):
    """Remind students one working day before reply_by, tell offices about overdue requests
    and about students who did not answer in time. Each reminder is sent once. Caller commits.
    Returns {"student_reminders", "office_overdue", "no_answer"}."""
    on = on or today()
    counts = {"student_reminders": 0, "office_overdue": 0, "no_answer": 0}
    waiting = Request.query.filter(Request.status == RequestStatus.needs_info, Request.reply_by.isnot(None)).all()
    for req in waiting:
        left = working_days_between(on, req.reply_by)
        if req.reply_by < on:
            if _remind_once(req, f"no-answer:{req.reply_by.isoformat()}"):
                notify_staff(req, "office_no_answer", lambda: _("No answer to %(number)s", number=req.display_number),
                             lambda: _("The student did not answer request %(number)s (“%(form)s”) by %(date)s. You "
                                       "can wait, remind them or reject the request.", number=req.display_number,
                                       form=_(req.form_title), date=fmt(req.reply_by)))
                counts["no_answer"] += 1
        elif left <= 1 and _remind_once(req, f"reply-soon:{req.reply_by.isoformat()}"):
            notify(req_owner(req), req, "reply_reminder",
                   lambda: _("Answer request %(number)s by %(date)s", number=req.display_number, date=fmt(req.reply_by)),
                   lambda: _("The %(office)s is waiting for your answer to request %(number)s (“%(form)s”). Please "
                             "answer by %(date)s in UniFlow → My requests.", office=_office(req),
                             number=req.display_number, form=_(req.form_title), date=fmt(req.reply_by)),
                   action_required=True)
            counts["student_reminders"] += 1
    overdue = Request.query.filter(Request.status.in_((RequestStatus.submitted, RequestStatus.in_review)),
                                   Request.due_date < on).all()
    for req in overdue:
        if _remind_once(req, f"overdue:{req.due_date.isoformat()}"):
            notify_staff(req, "office_overdue", lambda: _("%(number)s is overdue", number=req.display_number),
                         lambda: _("Request %(number)s (“%(form)s”) had to be answered by %(date)s. Please process it "
                                   "or forward it to the right office.", number=req.display_number,
                                   form=_(req.form_title), date=fmt(req.due_date)))
            counts["office_overdue"] += 1
    return counts


def find_request(ref):
    """By UUID or by number ("REQ-000042" or "42")."""
    ref = str(ref or "").strip()
    try:
        return db.session.get(Request, uuid.UUID(ref))
    except ValueError:
        pass
    digits = ref.upper().removeprefix("REQ-").lstrip("0") or "0"
    if digits.isdigit():
        return Request.query.filter_by(number=int(digits)).first()
    return None


# ---------------------------------------------------------------------------
# Student API
# ---------------------------------------------------------------------------
STAFF_KINDS = ("office_reply", "office_forwarded", "office_withdrawn", "office_overdue", "office_no_answer",
               "office_nudge")


def notification_dict(n):
    if n.request_id is None:
        url = None
    elif n.kind in STAFF_KINDS:
        url = f"/staff/requests/{n.request_id}"
    else:
        url = f"/requests?open={n.request_id}"
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "action_required": n.action_required,
        "read": n.read_at is not None,
        "request_id": str(n.request_id) if n.request_id else None,
        "url": url,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


def unread_count(user_id):
    return Notification.query.filter_by(user_id=user_id, read_at=None).count()


@bp.get("")
@login_required_api
def list_notifications():
    rows = (Notification.query.filter_by(user_id=g.user.id)
            .order_by(Notification.created_at.desc(), Notification.id.desc()).limit(MAX_LIST).all())
    return jsonify({"notifications": [notification_dict(n) for n in rows],
                    "unread": unread_count(g.user.id)}), 200


@bp.get("/unread-count")
@login_required_api
def get_unread_count():
    return jsonify({"unread": unread_count(g.user.id)}), 200


@bp.post("/<int:note_id>/read")
@login_required_api
def mark_read(note_id):
    n = Notification.query.filter_by(id=note_id, user_id=g.user.id).first()
    if n is None:
        return error(_("Notification not found."), 404)
    if n.read_at is None:
        n.read_at = now_utc()
        db.session.commit()
    return jsonify({"unread": unread_count(g.user.id)}), 200


@bp.post("/read-all")
@login_required_api
def mark_all_read():
    Notification.query.filter_by(user_id=g.user.id, read_at=None).update({"read_at": now_utc()})
    db.session.commit()
    return jsonify({"unread": 0}), 200


# ---------------------------------------------------------------------------
# Staff API (the same actions as the staff pages, US13)
# ---------------------------------------------------------------------------
@staff_bp.patch("/<ref>/status")
@login_required_api
def staff_change_status(ref):
    if g.user.role not in (UserRole.staff, UserRole.admin):
        return error(_("Only university staff can change the status of a request."), 403)
    req = find_request(ref)
    if req is None or not can_view(g.user, req):
        return error(_("Request not found."), 404)
    if not can_process(g.user, req):
        return error(_("This request is handled by the %(office)s. You can forward it or remind the office.",
                       office=_office(req)), 403)
    data = request.get_json(silent=True) or {}
    try:
        change_status(req, data.get("status"), data.get("note"), actor=g.user)
    except StatusChangeError as exc:
        db.session.rollback()
        return error(str(exc), 400)
    db.session.commit()
    return jsonify({"id": str(req.id), "number": req.display_number, "status": req.status.value}), 200

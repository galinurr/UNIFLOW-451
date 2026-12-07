"""Administrator tools for student and applicant accounts and their UniFlow records.

- list students or applicants, search by name, email or student ID;
- create a student account that already carries the faculty and program (so dean's office
  requests are routed right from the first day); the student chooses their own password
  at the first login;
- edit the profile and the sign-in email, reset the password, deactivate / reactivate;
- enrol an admitted applicant as a student (university email + academic data), keeping
  everything the applicant already submitted;
- delete an account with all its records (irreversible; deactivation is the safer choice)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from werkzeug.security import generate_password_hash

from l10n import _

from .auth import is_university_email, student_email_message
from .extensions import db
from .models import Document, Request, User, UserRole
from .notifications import notify
from .profile import FACULTIES, PROFILE_CLEANERS
from .staff import AccountError, clean_name, set_active, set_temporary_password, validated_email, validated_password
from .verification import now_utc
from .workflows import workspace_roles

bp = Blueprint("students", __name__)
admin_only = workspace_roles(UserRole.admin)
PEOPLE_ROLES = (UserRole.student, UserRole.applicant)


def get_student(student_id):
    """A student or an applicant (both are managed on these pages)."""
    student = db.get_or_404(User, student_id)
    if student.role not in PEOPLE_ROLES:
        abort(404)
    return student


def profile_from_form(form, require_academic):
    """Clean the profile fields of a form. Raises AccountError."""
    values = {}
    for field, clean in PROFILE_CLEANERS.items():
        try:
            values[field] = clean(form.get(field) or None)
        except ValueError as exc:
            raise AccountError(str(exc)) from None
    if require_academic and not (values["faculty"] and values["program"]):
        raise AccountError(_("Enter the student's faculty and program (major)."))
    return values


def university_email(value, person=None):
    email = validated_email(value, person)
    if not is_university_email(email):
        raise AccountError(student_email_message())
    return email


@bp.get("/admin/students")
@admin_only
def student_list():
    role = UserRole.applicant if request.args.get("role") == "applicant" else UserRole.student
    document_counts = (db.session.query(Document.user_id.label("user_id"),
                                         func.count(Document.id).label("document_count"))
                       .group_by(Document.user_id).subquery())
    request_counts = (db.session.query(Request.user_id.label("user_id"),
                                        func.count(Request.id).label("request_count"))
                      .group_by(Request.user_id).subquery())
    query = (db.session.query(
        User, func.coalesce(document_counts.c.document_count, 0),
        func.coalesce(request_counts.c.request_count, 0))
        .outerjoin(document_counts, document_counts.c.user_id == User.id)
        .outerjoin(request_counts, request_counts.c.user_id == User.id)
        .filter(User.role == role))
    search = (request.args.get("q") or "").strip()[:120]
    if search:
        term = f"%{search}%"
        query = query.filter(or_(User.full_name.ilike(term), User.email.ilike(term), User.student_id.ilike(term)))
    page = query.order_by(User.full_name, User.email).paginate(per_page=25, error_out=False)
    totals = dict(db.session.query(User.role, func.count(User.id))
                  .filter(User.role.in_(PEOPLE_ROLES)).group_by(User.role).all())
    return render_template("students.html", user=g.user, active="students", page=page, role=role.value,
                           total_students=totals.get(UserRole.student, 0),
                           total_applicants=totals.get(UserRole.applicant, 0), search=search)


@bp.route("/admin/students/new", methods=["GET", "POST"])
@admin_only
def add_student():
    values = {"full_name": "", "email": "", "student_id": "", "faculty": "", "program": "",
              "year_of_study": "", "phone": ""}
    if request.method == "POST":
        values = {key: (request.form.get(key) or "").strip() for key in values}
        try:
            full_name = clean_name(values["full_name"])
            email = university_email(values["email"])
            password = validated_password(request.form.get("password") or "")
            profile = profile_from_form(request.form, require_academic=True)
        except AccountError as exc:
            flash(str(exc))
        else:
            now = now_utc()
            student = User(full_name=full_name, email=email, password_hash=generate_password_hash(password),
                           role=UserRole.student, email_verified_at=now, onboarded_at=now,
                           must_change_password=True, **profile)
            db.session.add(student)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash(_("An account with this email already exists."))
            else:
                flash(_("Student account created with the faculty and program. Share the initial password securely: "
                      "the student chooses their own password at the first login."))
                return redirect(url_for(".student_detail", student_id=student.id))
    return render_template("student_new.html", user=g.user, active="students", values=values, faculties=FACULTIES)


@bp.get("/admin/students/<uuid:student_id>")
@admin_only
def student_detail(student_id):
    student = get_student(student_id)
    documents = (Document.query.filter_by(user_id=student.id)
                 .options(joinedload(Document.classification))
                 .order_by(Document.uploaded_at.desc()).all())
    requests = (Request.query.filter_by(user_id=student.id)
                .options(joinedload(Request.department), joinedload(Request.attachments),
                         joinedload(Request.history))
                .order_by(Request.submitted_at.desc(), Request.number.desc()).all())
    return render_template("student_detail.html", user=g.user, active="students", student=student,
                           documents=documents, requests=requests, faculties=FACULTIES)


def _back(student):
    return redirect(url_for(".student_detail", student_id=student.id))


@bp.post("/admin/students/<uuid:student_id>/profile")
@admin_only
def edit_student(student_id):
    student = get_student(student_id)
    try:
        student.full_name = clean_name(request.form.get("full_name"))
        email = request.form.get("email")
        student.email = (university_email(email, student) if student.role == UserRole.student
                         else validated_email(email, student))
        for field, value in profile_from_form(request.form, require_academic=False).items():
            setattr(student, field, value)
        db.session.commit()
        flash(_("Profile saved. New requests use these details; requests already submitted keep theirs."))
    except AccountError as exc:
        db.session.rollback()
        flash(str(exc))
    except IntegrityError:
        db.session.rollback()
        flash(_("An account with this email already exists."))
    return _back(student)


@bp.post("/admin/students/<uuid:student_id>/password")
@admin_only
def reset_student_password(student_id):
    student = get_student(student_id)
    try:
        set_temporary_password(student, request.form.get("password") or "")
        db.session.commit()
        flash(_("Temporary password set. The account chooses its own password at the next login."))
    except AccountError as exc:
        flash(str(exc))
    return _back(student)


@bp.post("/admin/students/<uuid:student_id>/active")
@admin_only
def toggle_student(student_id):
    student = get_student(student_id)
    active = request.form.get("active") == "1"
    try:
        set_active(g.user, student, active)
        db.session.commit()
        flash(_("Account reactivated.") if active else
              _("Account deactivated: it cannot log in. Its documents and requests are kept."))
    except AccountError as exc:
        db.session.rollback()
        flash(str(exc))
    return _back(student)


@bp.post("/admin/students/<uuid:student_id>/enrol")
@admin_only
def enrol_applicant(student_id):
    """An admitted applicant becomes a student: university email + academic data.
    Their documents and requests stay with the account."""
    person = get_student(student_id)
    if person.role != UserRole.applicant:
        flash(_("Only an applicant can be enrolled."))
        return _back(person)
    old_email = person.email
    try:
        email = university_email(request.form.get("email"), person)
        profile = profile_from_form(request.form, require_academic=True)
        if not profile["student_id"]:
            raise AccountError(_("Enter the student ID given at enrolment."))
        profile["phone"] = profile["phone"] or person.phone
    except AccountError as exc:
        flash(str(exc))
        return _back(person)
    person.role = UserRole.student
    person.email = email
    for field, value in profile.items():
        setattr(person, field, value)
    notify(person, None, "account_enrolled", lambda: _("You are now a student in UniFlow"),
           lambda: _("Welcome to the university! Your UniFlow account is now a student account. From now on sign in "
                     "with %(email)s (not %(old)s); your password is unchanged. Your documents and requests are kept.",
                     email=email, old=old_email))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(_("An account with this email already exists."))
        return _back(person)
    flash(_("%(name)s is now a student (%(email)s). Their documents and requests were kept.", name=person.full_name,
            email=email))
    return _back(person)


@bp.post("/admin/students/<uuid:student_id>/delete")
@admin_only
def delete_student(student_id):
    student = get_student(student_id)
    confirmation = (request.form.get("confirm_email") or "").strip().lower()
    if confirmation != student.email:
        flash(_("The email confirmation did not match. The account was not deleted."))
        return _back(student)
    email, role = student.email, student.role
    db.session.delete(student)
    db.session.commit()
    flash(_("Account %(email)s and its associated records were deleted.", email=email))
    return redirect(url_for(".student_list", role="applicant" if role == UserRole.applicant else None))

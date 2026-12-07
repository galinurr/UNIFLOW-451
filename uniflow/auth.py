"""US1: registration (with email verification), login, logout, current user.

Rules:
- students and applicants (future students) may register with any valid email;
- every new account must confirm its email with a 6-digit code before it can log in.
"""
import re
import uuid
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from l10n import N_, _, get_locale

from .errors import error
from .i18n import remember_language
from .extensions import db
from .mailer import MailError
from .models import SELF_REGISTER_ROLES, User, UserRole
from .verification import check_code, code_is_active, issue_code, normalize_code, now_utc, resend_wait_seconds

bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
MIN_PASSWORD = 8
MAX_PASSWORD = 256
DUPLICATE_EMAIL_MSG = N_("This email is already registered")
PENDING_EMAIL_MSG = N_("This email is already registered but not confirmed yet. "
                     "Enter the code from your inbox, or log in to get a new one.")
MAIL_FAILED_MSG = N_("We couldn't send the verification email. Please try again.")
REQUIRED_FIELDS = ("full_name", "email", "password", "role")
FIELD_NAMES = {"full_name": N_("full name"), "email": N_("email"), "password": N_("password"), "role": N_("role")}


# ---------------------------------------------------------------------------
# Session helpers
# ---------------------------------------------------------------------------
def load_current_user():
    """Always re-read the user from the session (never trust a stale g)."""
    g.user = None
    raw = session.get("user_id")
    if not raw:
        return None
    try:
        user = db.session.get(User, uuid.UUID(raw))
    except (ValueError, TypeError):
        user = None
    if user is None or not user.is_verified or not user.is_active:
        session.clear()  # account was deleted, deactivated, never confirmed, or cookie is garbage
        user = None
    g.user = user
    return user


def login_user(user):
    session.clear()  # prevent session fixation
    session["user_id"] = str(user.id)


def login_required_api(view):
    """JSON endpoints: 401 instead of a redirect."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if load_current_user() is None:
            return error(_("Not authenticated."), 401)
        return view(*args, **kwargs)
    return wrapped


# Pages a user whose password was set by an administrator may still open:
# the profile (to choose a new password) and the endpoints that save it.
PASSWORD_CHANGE_ENDPOINTS = ("pages.profile", "account.update_password", "account.update_details")


def login_required_page(view):
    """HTML pages: anonymous visitors go to /login. A user who must change the
    password an administrator gave them is sent to the profile first."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if load_current_user() is None:
            return redirect(url_for("auth.login_page"))
        if g.user.must_change_password and request.endpoint not in PASSWORD_CHANGE_ENDPOINTS:
            return redirect(url_for("pages.profile", must="password"))
        return view(*args, **kwargs)
    return wrapped


def wants_html():
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return best == "text/html"


def login_required_hybrid(view):
    """For URLs opened both by the browser and by fetch(): a browser
    navigation without a session is redirected to /login, a script gets 401."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if load_current_user() is None:
            if wants_html():
                return redirect(url_for("auth.login_page"))
            return error(_("Not authenticated."), 401)
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------------------
# Validation (US1 rules)
# ---------------------------------------------------------------------------
def _as_text(value):
    return value.strip() if isinstance(value, str) else ""


def student_domain():
    return current_app.config.get("STUDENT_EMAIL_DOMAIN", "uniflow.edu")


def is_university_email(email, domain=None):
    """name@uniflow.edu or name@stu.uniflow.edu -> True; name@notuniflow.edu -> False."""
    domain = domain or student_domain()
    host = email.rsplit("@", 1)[-1].lower()
    return host == domain or host.endswith("." + domain)


def student_email_message():
    d = student_domain()
    return _("Students must register with their university email (ending in @%(domain)s, for example "
             "name@stu.%(domain)s). Applicants can use any email.", domain=d)


def validate_registration(data):
    """Return (clean_data, None) or (None, error_message)."""
    clean = {
        "full_name": re.sub(r"\s+", " ", _as_text(data.get("full_name"))),
        "email": _as_text(data.get("email")).lower(),
        "password": data.get("password") if isinstance(data.get("password"), str) else "",
        "role": _as_text(data.get("role")).lower(),
    }
    missing = [f for f in REQUIRED_FIELDS if not clean[f].strip()]
    if missing:
        names = ", ".join(_(FIELD_NAMES[f]) for f in missing)
        return None, _("Required fields cannot be empty: %(fields)s.", fields=names)
    if len(clean["full_name"]) < 2 or len(clean["full_name"]) > 120:
        return None, _("Full name must be between 2 and 120 characters.")
    if len(clean["email"]) > 254 or not EMAIL_RE.match(clean["email"]) or ".." in clean["email"]:
        return None, _("Please enter a valid email address.")
    if clean["role"] not in SELF_REGISTER_ROLES:
        return None, _("Role must be either student or applicant.")
    if len(clean["password"]) < MIN_PASSWORD:
        return None, _("Password must be at least %(num)s characters long.", num=MIN_PASSWORD)
    if len(clean["password"]) > MAX_PASSWORD:
        return None, _("Password must be at most %(num)s characters long.", num=MAX_PASSWORD)
    return clean, None


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@bp.get("/register")
def register_page():
    if load_current_user():
        return redirect(url_for("pages.workspace"))
    return render_template("register.html")


@bp.get("/login")
def login_page():
    if load_current_user():
        return redirect(url_for("pages.workspace"))
    return render_template("login.html")


@bp.get("/verify")
def verify_page():
    if load_current_user():
        return redirect(url_for("pages.workspace"))
    email = _as_text(request.args.get("email")).lower()[:254]
    # Use the actual server-side cooldown. After a failed SMTP delivery there
    # is no active code, and the user must be allowed to retry right away.
    user = User.query.filter_by(email=email).first() if email else None
    seconds = resend_wait_seconds(user) if user and not user.is_verified else 0
    return render_template("verify.html", email=email, resend_seconds=seconds)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
@bp.post("/api/register")
def api_register():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    clean, message = validate_registration(data)
    if message:
        return error(message, 400)  # invalid data never reaches the database

    user = User.query.filter_by(email=clean["email"]).first()
    if user is not None:
        if user.is_verified:
            return error(DUPLICATE_EMAIL_MSG, 409)
        if code_is_active(user):
            return error(PENDING_EMAIL_MSG, 409)
        # Unconfirmed account whose code has expired: the mailbox owner may start over.
        user.full_name = clean["full_name"]
        user.password_hash = generate_password_hash(clean["password"])
        user.role = UserRole(clean["role"])
    else:
        user = User(
            full_name=clean["full_name"],
            email=clean["email"],
            password_hash=generate_password_hash(clean["password"]),
            role=UserRole(clean["role"]),
            language=get_locale(),   # the code email and later notifications use this language
        )
        db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:  # two requests raced past the check above
        db.session.rollback()
        return error(DUPLICATE_EMAIL_MSG, 409)

    session.clear()  # nobody is logged in until the email is confirmed
    try:
        issue_code(user)
    except MailError:
        return error(MAIL_FAILED_MSG, 503)

    return jsonify({
        "message": _("Account created. We sent a 6-digit code to %(email)s.", email=user.email),
        "verification_required": True,
        "email": user.email,
        "user": user.to_dict(),
    }), 201


@bp.post("/api/verify-email")
def api_verify_email():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    email = _as_text(data.get("email")).lower()
    code = normalize_code(data.get("code"))
    if not email:
        return error(_("Email is required."), 400)
    if code is None:
        return error(_("Enter the 6-digit code from the email."), 400)

    user = User.query.filter_by(email=email).first()
    if user is None:
        return error(_("There is no active code. Request a new one."), 400)
    if user.is_verified:
        return error(_("This email is already confirmed. Please log in."), 409)

    ok, message, status = check_code(user, code)
    if not ok:
        return error(message, status)

    login_user(user)
    remember_language(user)
    return jsonify({"message": _("Email confirmed. Welcome to UniFlow!"),
                    "user": user.to_dict(), "next": url_for("pages.welcome")}), 200


@bp.post("/api/resend-code")
def api_resend_code():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    email = _as_text(data.get("email")).lower()
    if not email:
        return error(_("Email is required."), 400)
    generic = {"message": _("If this email has an unconfirmed account, a new code has been sent."),
               "retry_after": current_app.config["VERIFICATION_RESEND_SECONDS"]}

    user = User.query.filter_by(email=email).first()
    if user is None or user.is_verified:
        return jsonify(generic), 200
    wait = resend_wait_seconds(user)
    if wait > 0:
        resp = jsonify({"error": _("Please wait %(seconds)s s before requesting a new code.", seconds=wait), "retry_after": wait})
        return resp, 429
    try:
        issue_code(user)
    except MailError:
        return error(MAIL_FAILED_MSG, 503)
    return jsonify(generic), 200


@bp.post("/api/login")
def api_login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    email = _as_text(data.get("email")).lower()
    password = data.get("password") if isinstance(data.get("password"), str) else ""
    if not email or not password:
        return error(_("Please enter your email and password."), 400)

    user = User.query.filter_by(email=email).first()
    if user is None or not check_password_hash(user.password_hash, password):
        return error(_("Incorrect email or password."), 401)
    if not user.is_active:
        return error(_("This account is deactivated. Please contact the UniFlow administrator."), 403)
    if not user.is_verified:
        return jsonify({
            "error": _("Please confirm your email first. Enter the code we sent you or request a new one."),
            "verification_required": True,
            "email": user.email,
        }), 403

    login_user(user)
    user.last_login_at = now_utc()
    db.session.commit()
    resp = jsonify({"user": user.to_dict(), "must_change_password": user.must_change_password})
    remember_language(user, resp)   # the account's language, or save the one used now
    return resp, 200


@bp.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"logged_out": True}), 200


@bp.get("/api/me")
@login_required_api
def api_me():
    return jsonify({"user": g.user.to_dict()}), 200

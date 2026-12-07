"""HTML pages: landing, workspace, profile, forms, search, requests and history."""
from functools import wraps

from flask import Blueprint, g, redirect, render_template, request, url_for

from .auth import load_current_user, login_required_page
from .models import SELF_REGISTER_ROLES

bp = Blueprint("pages", __name__)


def student_page(view):
    """Pages of a student's own paperwork (documents, checklist, requests, history, profile).
    Staff and administrators work in Incoming requests instead."""
    @login_required_page
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user.role.value not in SELF_REGISTER_ROLES:
            return redirect(url_for("workflows.inbox"))
        return view(*args, **kwargs)
    return wrapped


@bp.get("/")
def landing():
    """Public main page. Logged-in users see a shortcut to their workspace."""
    return render_template("landing.html", user=load_current_user())


@bp.get("/dashboard")
@student_page
def dashboard():
    """Overview of the student's documents, requests and notifications.
    All figures are loaded from the existing APIs (/api/profile, /api/notifications)."""
    if g.user.onboarded_at is None:  # first visit after confirming the email
        return redirect(url_for("pages.welcome"))
    return render_template("dashboard.html", user=g.user, active="dashboard")


@bp.get("/app")
@student_page
def workspace():
    if g.user.onboarded_at is None:  # first visit after confirming the email
        return redirect(url_for("pages.welcome"))
    return render_template("index.html", user=g.user, active="documents")


@bp.get("/welcome")
@student_page
def welcome():
    return render_template("welcome.html", user=g.user)


@bp.get("/profile")
@login_required_page
def profile():
    """Everyone's own profile. Students and applicants: personal and academic details
    (JS page). Staff and administrators: account, office, capabilities and workload."""
    if g.user.role.value not in SELF_REGISTER_ROLES:
        from .account import account_page
        return account_page()
    from .profile import FACULTIES
    return render_template("profile.html", user=g.user, active="profile", faculties=FACULTIES)


@bp.get("/checklist")
@student_page
def checklist_page():
    """Personal document checklist for a goal."""
    return render_template("checklist.html", user=g.user, active="checklist")


@bp.get("/forms")
@login_required_page
def forms():
    """US6 "Find a form" is now part of the search page (search + forms catalogue)."""
    return redirect(url_for("pages.search_page") + "#catalog")


@bp.get("/search")
@login_required_page
def search_page():
    """US6 + US15: one page — smart search over regulations, forms and the
    user's own documents, plus the catalogue of all forms by category."""
    return render_template("search.html", user=g.user, active="search")


@bp.get("/requests")
@student_page
def requests_page():
    return render_template("requests.html", user=g.user, active="requests", mode="list", form_code="")


@bp.get("/requests/new")
@student_page
def new_request_page():
    code = (request.args.get("form") or "").strip().upper()[:40]
    return render_template("requests.html", user=g.user, active="requests", mode="new", form_code=code)


@bp.get("/history")
@student_page
def history_page():
    return render_template("history.html", user=g.user, active="history")


@bp.get("/notifications")
@login_required_page
def notifications_page():
    return render_template("notifications.html", user=g.user, active="notifications")

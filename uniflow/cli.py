"""`flask seed` — departments, staff/admin accounts, the forms catalogue and
the procedures knowledge base (US6). Idempotent.
Staff and admin accounts are created only here, never via /api/register."""
import os

import click
from flask import current_app
from werkzeug.security import generate_password_hash

from .extensions import db
from .knowledge import routing_conflicts, seed_knowledge
from .models import Department, User, UserRole
from .verification import now_utc

# (code, name, faculty). A dean's office serves the students of one faculty
# (users.faculty); every other office serves the whole university.
DEPARTMENTS = [
    ("DESK", "Advising Desk", None),
    ("REG", "Registrar's Office", None),
    ("ACAD", "Academic Affairs", None),
    ("MIL", "Military Department", None),
    ("IT", "IT Services", None),
    ("DEAN-ENS", "Dean's Office — Engineering and Natural Sciences", "Faculty of Engineering and Natural Sciences"),
    ("DEAN-BS", "Dean's Office — Business School", "Business School"),
    ("DEAN-LSS", "Dean's Office — Law and Social Sciences", "Faculty of Law and Social Sciences"),
    ("DEAN-EH", "Dean's Office — Education and Humanities", "Faculty of Education and Humanities"),
    ("ADM", "Admissions Office", None),
    ("FIN", "Finance and Accounting", None),
    ("DORM", "Student Housing", None),
]
DESK_CODE = "DESK"   # sees every request, corrects wrong routing

# ---------------------------------------------------------------------------
# Development only: demo accounts, so every office and every role can be shown.
# Staff and students use the university domain uniflow.edu (STUDENT_EMAIL_DOMAIN), so a
# student demo address passes the US1 university-email rule. Applicants use example.com
# (reserved for examples, RFC 2606). Mail to these domains is never sent: it is printed to
# the server log instead (MAIL_SUPPRESS_DOMAINS in config.py), so no real mailbox is written to.
# The two system accounts staff@uniflow.edu (Advising Desk) and admin@uniflow.edu come
# from SEED_STAFF_* / SEED_ADMIN_* (see DEV_DEFAULTS below).
# ---------------------------------------------------------------------------
DEMO_STAFF_DOMAIN = "uniflow.edu"
DEMO_STUDENT_DOMAIN = "uniflow.edu"
DEMO_APPLICANT_DOMAIN = "example.com"
STUDENT_PASSWORD = "Student-Password-2026"
APPLICANT_PASSWORD = "Applicant-Password-2026"

ENS = "Faculty of Engineering and Natural Sciences"
BS = "Business School"
LSS = "Faculty of Law and Social Sciences"
EH = "Faculty of Education and Humanities"

# One staff member for each office except the Advising Desk (staff@uniflow.edu works there).
# (login, full name, password, office code, position)
DEMO_STAFF = [
    ("registrar", "Registrar Officer", "Registrar-Password-2026", "REG", "Registrar officer"),
    ("academic", "Academic Affairs Officer", "Academic-Password-2026", "ACAD", "Academic affairs specialist"),
    ("military", "Military Department Officer", "Military-Password-2026", "MIL", "Military records officer"),
    ("it", "IT Services Officer", "It-Password-2026", "IT", "IT support engineer"),
    ("dean.ens", "Dean's Office ENS Officer", "DeanENS-Password-2026", "DEAN-ENS", "Dean's office coordinator"),
    ("dean.bs", "Dean's Office BS Officer", "DeanBS-Password-2026", "DEAN-BS", "Dean's office coordinator"),
    ("dean.lss", "Dean's Office LSS Officer", "DeanLSS-Password-2026", "DEAN-LSS", "Dean's office coordinator"),
    ("dean.eh", "Dean's Office EH Officer", "DeanEH-Password-2026", "DEAN-EH", "Dean's office coordinator"),
    ("admissions", "Admissions Officer", "Admissions-Password-2026", "ADM", "Admissions officer"),
    ("finance", "Finance Officer", "Finance-Password-2026", "FIN", "Accountant"),
    ("housing", "Student Housing Officer", "Housing-Password-2026", "DORM", "Housing coordinator"),
]

# Students: 5 per faculty, profile complete (student ID, faculty, program, year, phone), so
# dean's office forms go to the dean's office of their faculty.
# (login, full name, student ID, faculty, program, year of study)
DEMO_STUDENTS = [
    ("aruzhan.bekova", "Aruzhan Bekova", "220103001", ENS, "Computer Science", 3),
    ("nursultan.amanov", "Nursultan Amanov", "260103005", ENS, "Computer Science", 1),
    ("dana.zhaksybek", "Dana Zhaksybek", "250103006", ENS, "Information Systems", 2),
    ("timur.ospanov", "Timur Ospanov", "230103007", ENS, "Mathematics", 4),
    ("kamila.serikova", "Kamila Serikova", "240103008", ENS, "Software Engineering", 3),
    ("daniyar.sadykov", "Daniyar Sadykov", "220103002", BS, "Finance", 2),
    ("aliya.mukanova", "Aliya Mukanova", "260103009", BS, "Accounting and Audit", 1),
    ("arman.tulegenov", "Arman Tulegenov", "240103010", BS, "Management", 3),
    ("saule.ismailova", "Saule Ismailova", "250103011", BS, "Marketing", 2),
    ("ruslan.kenzhebayev", "Ruslan Kenzhebayev", "230103012", BS, "Economics", 4),
    ("madina.omarova", "Madina Omarova", "220103003", LSS, "International Law", 4),
    ("aigul.baimukhamedova", "Aigul Baimukhamedova", "260103013", LSS, "Jurisprudence", 1),
    ("askar.zhumabekov", "Askar Zhumabekov", "250103014", LSS, "International Relations", 2),
    ("zarina.kassymova", "Zarina Kassymova", "240103015", LSS, "Journalism", 3),
    ("bekzat.nurlanuly", "Bekzat Nurlanuly", "230103016", LSS, "Political Science", 4),
    ("yerlan.abenov", "Yerlan Abenov", "220103004", EH, "Foreign Language Teacher Education", 1),
    ("akbota.yesenova", "Akbota Yesenova", "250103017", EH, "Pedagogy and Psychology", 2),
    ("dias.mukhtarov", "Dias Mukhtarov", "240103018", EH, "Translation Studies", 3),
    ("gulnaz.alimzhanova", "Gulnaz Alimzhanova", "260103019", EH, "Primary Education", 1),
    ("yersultan.karimov", "Yersultan Karimov", "230103020", EH, "Kazakh Language and Literature", 4),
]

# Applicants (future students): any email, only the phone in the profile.
# (login, full name)
DEMO_APPLICANTS = [
    ("aigerim.nurlanova", "Aigerim Nurlanova"),
    ("alikhan.saparov", "Alikhan Saparov"),
    ("ayana.temirkhanova", "Ayana Temirkhanova"),
    ("miras.dauletov", "Miras Dauletov"),
    ("tomiris.abdrakhmanova", "Tomiris Abdrakhmanova"),
    ("sanzhar.beisenov", "Sanzhar Beisenov"),
    ("aidana.kuanyshbekova", "Aidana Kuanyshbekova"),
    ("yernar.tokhtarov", "Yernar Tokhtarov"),
    ("inkar.zhanibekova", "Inkar Zhanibekova"),
    ("adil.rakhimov", "Adil Rakhimov"),
    ("moldir.sultanova", "Moldir Sultanova"),
]

# Demo addresses of earlier versions -> the addresses above. `flask seed` renames an old
# account (keeping its documents and requests) if the new address is still free.
LEGACY_DEMO_EMAILS = {
    # version with demo.sdu.edu.kz addresses
    **{f"{login}@demo.sdu.edu.kz": f"{login}@{DEMO_STAFF_DOMAIN}" for login, *_ in DEMO_STAFF},
    **{f"{login}@stu.demo.sdu.edu.kz": f"{login}@{DEMO_STUDENT_DOMAIN}" for login, *_ in DEMO_STUDENTS},
    # first demo accounts (one student per faculty)
    "student.ens@uniflow.edu": f"aruzhan.bekova@{DEMO_STUDENT_DOMAIN}",
    "student.bs@uniflow.edu": f"daniyar.sadykov@{DEMO_STUDENT_DOMAIN}",
    "student.lss@uniflow.edu": f"madina.omarova@{DEMO_STUDENT_DOMAIN}",
    "student.eh@uniflow.edu": f"yerlan.abenov@{DEMO_STUDENT_DOMAIN}",
    "applicant@uniflow.edu": f"aigerim.nurlanova@{DEMO_APPLICANT_DOMAIN}",
}


def demo_phone(n):
    return f"+7 701 000 {n // 100:02d} {n % 100:02d}"


def demo_accounts():
    """[(email, full name, password, role, extra columns)] of every demo account."""
    rows = []
    for login, name, password, office, title in DEMO_STAFF:
        rows.append((f"{login}@{DEMO_STAFF_DOMAIN}", name, password, "staff", {"office": office, "job_title": title}))
    for n, (login, name, student_id, faculty, program, year) in enumerate(DEMO_STUDENTS, start=1):
        rows.append((f"{login}@{DEMO_STUDENT_DOMAIN}", name, STUDENT_PASSWORD, "student",
                     {"student_id": student_id, "faculty": faculty, "program": program,
                      "year_of_study": year, "phone": demo_phone(n)}))
    for n, (login, name) in enumerate(DEMO_APPLICANTS, start=101):
        rows.append((f"{login}@{DEMO_APPLICANT_DOMAIN}", name, APPLICANT_PASSWORD, "applicant",
                     {"phone": demo_phone(n)}))
    return rows


DEV_DEFAULTS = {
    "staff": ("staff@uniflow.edu", "Staff Member", "Staff-Password-2026"),
    "admin": ("admin@uniflow.edu", "System Administrator", "Admin-Password-2026"),
}


def _account(role):
    prefix = f"SEED_{role.upper()}_"
    email_d, name_d, pass_d = DEV_DEFAULTS[role]
    email = os.environ.get(prefix + "EMAIL", email_d).strip().lower()
    password = os.environ.get(prefix + "PASSWORD")
    if not password:
        if current_app.config["ENV_NAME"] == "production":
            raise click.ClickException(f"Set {prefix}PASSWORD before seeding production.")
        password = pass_d
        click.echo(f"  ! {prefix}PASSWORD not set, using the development default for {email}")
    return email, os.environ.get(prefix + "NAME", name_d), password


def seed_departments():
    for code, name, faculty in DEPARTMENTS:
        dep = Department.query.filter_by(code=code).first()
        if dep is None:
            db.session.add(Department(code=code, name=name, faculty=faculty))
        else:
            dep.name, dep.faculty = name, faculty
    db.session.commit()


def rename_legacy_demo_accounts(keep=()):
    """Move demo accounts of earlier versions to the current addresses (data is kept).
    `keep`: addresses that are configured as seed accounts and must not move."""
    renamed = 0
    for old, new in LEGACY_DEMO_EMAILS.items():
        if old in keep:
            continue
        person = User.query.filter_by(email=old).first()
        if person is not None and User.query.filter_by(email=new).first() is None:
            person.email = new
            renamed += 1
            click.echo(f"  demo: {old} -> {new}")
    if renamed:
        db.session.flush()
    return renamed


def seed_demo_accounts(keep=()):
    """Development only: one staff member per office, 20 students (5 per faculty) and
    11 applicants. Existing accounts keep their password and profile; an empty position
    of a demo staff member is filled in."""
    rename_legacy_demo_accounts(keep)
    now = now_utc()  # trusted demo accounts: no email code, no welcome tour
    offices = {d.code: d.id for d in Department.query.all()}
    created = 0
    for email, name, password, role, extra in demo_accounts():
        extra = dict(extra)
        office = extra.pop("office", None)
        if office:
            extra["department_id"] = offices[office]
        person = User.query.filter_by(email=email).first()
        if person is not None:
            if role == "staff" and not person.job_title:
                person.job_title = extra.get("job_title")
            continue
        db.session.add(User(full_name=name, email=email, role=UserRole(role),
                            password_hash=generate_password_hash(password),
                            email_verified_at=now, onboarded_at=now, **extra))
        created += 1
        click.echo(f"  demo {role}: {email} / {password} created (development only)")
    click.echo(f"Demo accounts: {created} created, {len(demo_accounts()) - created} already existed.")
    return created


def register_cli(app):
    @app.cli.command("seed")
    def seed():
        """Create departments, staff/admin accounts, forms and FAQ."""
        seed_departments()
        click.echo(f"Departments: {len(DEPARTMENTS)}")
        report = {}
        forms, faq = seed_knowledge(report)
        click.echo(f"Forms: {forms}, FAQ entries: {faq}")
        r = report["routing"]
        click.echo(f"Routing rules: {r['added']} added, {r['updated']} brought up to date, "
                   f"{r['retired']} switched off (no longer in the seed), {r['kept']} edited by an administrator kept")
        conflicts = routing_conflicts()
        if conflicts:
            click.echo(f"  ! {len(conflicts)} routing rule(s) need a look: run `flask routing-check`")

        seed_emails = set()
        for role in ("staff", "admin"):
            email, name, password = _account(role)
            seed_emails.add(email)
            if User.query.filter_by(email=email).first():
                click.echo(f"  {role}: {email} already exists")
                continue
            now = now_utc()  # seeded accounts are trusted: no email code, no welcome tour
            desk = Department.query.filter_by(code=DESK_CODE).first() if role == "staff" else None
            db.session.add(User(full_name=name, email=email, role=UserRole(role),
                                department_id=desk.id if desk else None,
                                job_title="Advising Desk officer" if role == "staff" else "System administrator",
                                password_hash=generate_password_hash(password),
                                email_verified_at=now, onboarded_at=now))
            click.echo(f"  {role}: {email} created")
        if current_app.config["ENV_NAME"] == "development":
            seed_demo_accounts(keep=seed_emails)
        db.session.commit()
        click.echo("Seed complete.")

    @app.cli.command("staff-office")
    @click.argument("email")
    @click.argument("office")
    def staff_office(email, office):
        """Put a staff member in an office: flask staff-office registrar@uniflow.edu REG
        ("desk" = Advising Desk, "none" = no office: the person sees no requests)."""
        user = User.query.filter_by(email=email.strip().lower()).first()
        if user is None or user.role != UserRole.staff:
            raise click.ClickException(f"No staff account {email}.")
        from .staff import move_to_office   # same rule as the Team page: open requests go back to the queue
        code = office.strip().upper()
        if code == "NONE":
            dep, where = None, "no office (sees no requests)"
        else:
            dep = Department.query.filter_by(code=code).first()
            if dep is None:
                raise click.ClickException(f"Unknown office {office}. Codes: "
                                           + ", ".join(c for c, _n, _f in DEPARTMENTS) + ", none")
            where = dep.name
        released = move_to_office(user, dep)
        db.session.commit()
        click.echo(f"{user.email} now works in: {where}"
                   + (f" ({released} open request{'s' if released != 1 else ''} went back to the old office's queue)"
                      if released else ""))

    @app.cli.command("mail-check")
    @click.argument("recipient")
    def mail_check(recipient):
        """Send one SMTP test message: flask mail-check you@example.com."""
        from email.utils import parseaddr
        from .mailer import MailError, send_mail

        if parseaddr(recipient)[1] != recipient or "@" not in recipient:
            raise click.ClickException("Enter one valid recipient email address.")
        if current_app.config["MAIL_BACKEND"] != "smtp":
            raise click.ClickException("Set MAIL_BACKEND=smtp in .env first (console does not deliver mail).")
        try:
            send_mail(recipient, "UniFlow: SMTP test",
                      "Your UniFlow SMTP configuration can send email. "
                      "You can now register and receive a verification code.\n")
        except MailError as exc:
            raise click.ClickException(f"SMTP test failed: {exc}") from exc
        click.echo(f"SMTP accepted the message for {recipient}. Check Inbox and Spam.")

    @app.cli.command("request-status")
    @click.argument("ref")
    @click.argument("status")
    @click.option("--note", default=None, help="Message for the student (required for needs_info).")
    def request_status(ref, status, note):
        """US10 demo: change a request's status, e.g. flask request-status REQ-000001 in_review"""
        from .notifications import StatusChangeError, change_status, find_request
        req = find_request(ref)
        if req is None:
            raise click.ClickException(f"Request {ref} not found.")
        try:
            change_status(req, status, note)
        except StatusChangeError as exc:
            db.session.rollback()
            raise click.ClickException(str(exc))
        db.session.commit()
        click.echo(f"{req.display_number}: status is now {req.status.value}; the student was notified.")

    @app.cli.command("deadlines")
    def deadlines():
        """Deadline reminders, run once a day (cron): students one working day before they must
        answer, offices about overdue requests and unanswered "needs information" requests."""
        from .notifications import send_deadline_reminders
        counts = send_deadline_reminders()
        db.session.commit()
        click.echo("Reminders sent: {student_reminders} to students, {office_overdue} overdue and "
                   "{no_answer} unanswered requests to offices.".format(**counts))

    @app.cli.command("set-password")
    @click.argument("email")
    @click.option("--temporary", is_flag=True, help="The person must choose their own password at the next login.")
    @click.password_option(prompt="New password")
    def set_password(email, temporary, password):
        """Set any account's password, e.g. when the only administrator forgot theirs:
        flask set-password admin@uniflow.edu"""
        from .auth import MAX_PASSWORD, MIN_PASSWORD
        user = User.query.filter_by(email=email.strip().lower()).first()
        if user is None:
            raise click.ClickException(f"No account {email}.")
        if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise click.ClickException(f"Use {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
        user.password_hash = generate_password_hash(password)
        user.must_change_password = temporary
        user.is_active = True
        db.session.commit()
        click.echo(f"Password of {user.email} ({user.role.value}) changed"
                   + (" (temporary)." if temporary else ".") + " The account is active.")

    @app.cli.command("accounts")
    @click.option("--role", type=click.Choice([r.value for r in UserRole]), default=None)
    def accounts(role):
        """Overview of the accounts in the database: flask accounts [--role staff]"""
        query = User.query.order_by(User.role, User.department_id, User.email)
        if role:
            query = query.filter(User.role == UserRole(role))
        people = query.all()
        counts = {}
        for person in people:
            counts[person.role.value] = counts.get(person.role.value, 0) + 1
            office = person.department.code if person.department else ""
            state = "" if person.is_active else " [deactivated]"
            if not person.is_verified:
                state += " [email not confirmed]"
            click.echo(f"{person.role.value:<10} {office:<9} {person.email:<45} {person.full_name}{state}")
        click.echo("Total: " + ", ".join(f"{n} {r}" for r, n in sorted(counts.items())) if counts else "No accounts.")

    @app.cli.command("routing-check")
    @click.option("--deactivate", is_flag=True, help="Switch the listed rules off.")
    def routing_check(deactivate):
        """Rules that send a form to another office than its own, or never apply (e.g. a test
        rule left from a demo): flask routing-check [--deactivate]"""
        conflicts = routing_conflicts()
        if not conflicts:
            click.echo("Routing rules are consistent: every form goes to its own office.")
            return
        for c in conflicts:
            rule, form = c["rule"], c["form"]
            if c["kind"] == "overrides":
                click.echo(f"  {rule.name} (priority {rule.priority}): {form.code} -> {rule.target_name} "
                           f"instead of {c['own'].target_name}")
            else:
                click.echo(f"  {rule.name} (priority {rule.priority}): never applies to {form.code} "
                           f"({c['own'].name} comes first)")
        if deactivate:
            for rule in {c["rule"].id: c["rule"] for c in conflicts}.values():
                rule.is_active = False
                rule.customized = True
            db.session.commit()
            click.echo(f"Switched off {len({c['rule'].id for c in conflicts})} rule(s).")
        else:
            click.echo("Run with --deactivate to switch them off, or do it on the Document workflows page.")

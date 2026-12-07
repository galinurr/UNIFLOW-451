"""Cross-cutting requirements: configuration, error format, schema."""
import pytest
from sqlalchemy import inspect

from uniflow import create_app
from uniflow.extensions import db

from .helpers import register


def test_secret_key_required_in_production(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/x")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production")


def test_development_secret_rejected_in_production(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "dev-only-insecure-key-change-me")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/x")
    with pytest.raises(RuntimeError):
        create_app("production")


def test_database_url_required(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "x" * 64)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        create_app("development")


def test_secret_key_not_regenerated_on_start(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "k" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/x")
    assert create_app("production").config["SECRET_KEY"] == create_app("production").config["SECRET_KEY"] == "k" * 64


def test_render_style_database_url_normalized(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "k" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host:5432/db")
    assert create_app("production").config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql+psycopg://")


def test_uses_postgresql(app):
    assert app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql+psycopg://")
    with app.app_context():
        assert db.engine.dialect.name == "postgresql"


def test_schema_tables_and_indexes(app):
    with app.app_context():
        insp = inspect(db.engine)
        assert {"users", "departments", "documents", "document_classifications",
                "extracted_fields", "document_summaries", "email_verifications"} <= set(insp.get_table_names())
        user_cols = {c["name"] for c in insp.get_columns("users")}
        assert {"email_verified_at", "onboarded_at"} <= user_cols
        assert "ix_documents_user_id" in {i["name"] for i in insp.get_indexes("documents")}
        assert "ix_users_email" in {i["name"] for i in insp.get_indexes("users")}
        fk = insp.get_foreign_keys("documents")[0]
        assert fk["referred_table"] == "users" and fk["options"].get("ondelete") == "CASCADE"


def test_api_errors_have_uniform_format(auth_client):
    for resp in (
        auth_client.get("/api/documents/not-a-uuid"),
        auth_client.get("/api/documents/00000000-0000-0000-0000-000000000000"),
        auth_client.get("/api/nothing-here"),
        auth_client.put("/api/documents"),
    ):
        assert resp.status_code in (404, 405)
        assert set(resp.get_json()) == {"error"}


def test_me_requires_login(client):
    assert client.get("/api/me").status_code == 401
    register(client)
    assert client.get("/api/me").status_code == 200


def test_seed_creates_departments_staff_and_admin(app):
    from uniflow.models import Department, User, UserRole
    runner = app.test_cli_runner()
    result = runner.invoke(args=["seed"])
    assert result.exit_code == 0, result.output
    runner.invoke(args=["seed"])  # idempotent
    with app.app_context():
        assert Department.query.count() >= 5
        assert User.query.filter_by(role=UserRole.staff).count() == 1
        assert User.query.filter_by(role=UserRole.admin).count() == 1
        # seeded accounts can log in right away: no email code, no welcome tour
        assert all(u.email_verified_at and u.onboarded_at for u in User.query.all())



def test_demo_accounts_cover_every_office_and_role(app):
    """Development seed: one staff member per office, 20 students (5 per faculty), 11 applicants;
    staff and students on uniflow.edu (students pass the university-email rule), applicants on example.com."""
    from werkzeug.security import check_password_hash
    from uniflow.auth import is_university_email
    from uniflow.cli import DEPARTMENTS, demo_accounts, seed_demo_accounts, seed_departments
    from uniflow.mailer import is_suppressed
    from uniflow.models import User, UserRole
    with app.app_context():
        seed_departments()
        seed_demo_accounts()
        seed_demo_accounts()  # idempotent
        db.session.commit()
        offices = {u.department.code for u in User.query.filter_by(role=UserRole.staff)}
        assert offices == {code for code, _, _ in DEPARTMENTS} - {"DESK"}  # DESK: staff@uniflow.edu
        assert all(u.job_title for u in User.query.filter_by(role=UserRole.staff))
        students = User.query.filter_by(role=UserRole.student).all()
        assert len(students) == 20
        assert {s.faculty for s in students} == {f for _, _, f in DEPARTMENTS if f}
        assert all(s.profile_complete and is_university_email(s.email) for s in students)
        assert len({s.student_id for s in students}) == 20
        assert User.query.filter_by(role=UserRole.applicant).count() == 11
        for email, _, password, *_ in demo_accounts():
            assert check_password_hash(User.query.filter_by(email=email).one().password_hash, password)
            assert email.rsplit("@", 1)[1] in ("uniflow.edu", "example.com") and "sdu" not in email
            assert is_suppressed(email, ("example.com", "uniflow.edu"))
        applicants = User.query.filter_by(role=UserRole.applicant).all()
        assert all(a.email.endswith("@example.com") for a in applicants)


def test_old_demo_addresses_are_moved_with_their_data(app):
    from uniflow.cli import seed_demo_accounts, seed_departments
    from uniflow.models import User, UserRole
    from uniflow.verification import now_utc
    with app.app_context():
        seed_departments()
        db.session.add(User(full_name="Aruzhan Bekova", email="student.ens@uniflow.edu", role=UserRole.student,
                            password_hash="x", email_verified_at=now_utc(), onboarded_at=now_utc()))
        db.session.add(User(full_name="Registrar Officer", email="registrar@demo.sdu.edu.kz", role=UserRole.staff,
                            password_hash="x", email_verified_at=now_utc(), onboarded_at=now_utc()))
        db.session.commit()
        old_id = User.query.filter_by(email="student.ens@uniflow.edu").one().id
        staff_id = User.query.filter_by(email="registrar@demo.sdu.edu.kz").one().id
        seed_demo_accounts()
        db.session.commit()
        assert User.query.filter_by(email="student.ens@uniflow.edu").first() is None
        assert User.query.filter_by(email="aruzhan.bekova@uniflow.edu").one().id == old_id
        assert User.query.filter_by(email="registrar@uniflow.edu").one().id == staff_id
        assert User.query.filter(User.email.like("%sdu%")).count() == 0


def test_production_sends_real_email_by_default(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "k" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/x")
    monkeypatch.delenv("MAIL_BACKEND", raising=False)
    monkeypatch.delenv("MAIL_SERVER", raising=False)
    assert create_app("production").config["MAIL_BACKEND"] == "smtp"


def test_development_prints_email_to_console_without_smtp(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "k" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/x")
    monkeypatch.delenv("MAIL_BACKEND", raising=False)
    monkeypatch.delenv("MAIL_SERVER", raising=False)
    assert create_app("development").config["MAIL_BACKEND"] == "console"

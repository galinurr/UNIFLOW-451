"""Application configuration.

All secrets and connection strings come from environment variables
(locally: from a `.env` file, see `.env.example`). Nothing is generated at
start-up and nothing is stored on the local disk.

Config is read from the environment at *create_app() time* (not at import
time), so tests can change environment variables safely.
"""
import os

from dotenv import load_dotenv

load_dotenv()  # does not override variables that are already set

INSECURE_SECRET_PREFIXES = ("dev-", "change-me", "changeme")


def env_bool(name, default):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def on_vercel():
    """Vercel sets VERCEL=1 in its builds and functions."""
    return bool(os.environ.get("VERCEL"))

# Vercel Functions reject request bodies over 4.5 MB before Flask sees them
# (unless the project opts in with VERCEL_SUPPORT_LARGE_REQUEST_BODY=1, which allows 20 MiB).
VERCEL_BODY_LIMIT = 4_400_000
VERCEL_LARGE_BODY_LIMIT = 20 * 1024 * 1024 - 64 * 1024


def upload_limits():
    """(max size of one file, max size of one whole request) in bytes.

    Defaults: 20 MB per file and 50 MB per request off Vercel; on Vercel everything has to
    fit into one request body (4.5 MB, or 20 MiB with the large-body opt-in).
    MAX_UPLOAD_MB / MAX_REQUEST_MB override both."""
    if on_vercel():
        body = (VERCEL_LARGE_BODY_LIMIT if env_bool("VERCEL_SUPPORT_LARGE_REQUEST_BODY", False)
                else VERCEL_BODY_LIMIT)
        file_size, request_size = body - 64 * 1024, body
    else:
        file_size, request_size = 20 * 1024 * 1024, 50 * 1024 * 1024 + 256 * 1024
    if os.environ.get("MAX_UPLOAD_MB"):
        file_size = int(float(os.environ["MAX_UPLOAD_MB"]) * 1024 * 1024)
    if os.environ.get("MAX_REQUEST_MB"):
        request_size = int(float(os.environ["MAX_REQUEST_MB"]) * 1024 * 1024)
    # one file always has to fit into one request, envelope included
    file_size = min(file_size, request_size - 64 * 1024)
    return file_size, request_size


def engine_options():
    """Serverless functions are many small processes: keep each pool tiny and recycle
    connections before the database (Neon, Supabase) closes idle ones."""
    if on_vercel():
        return {"pool_pre_ping": True, "pool_size": 1, "max_overflow": 2, "pool_recycle": 280}
    return {"pool_pre_ping": True}


def normalize_db_url(url):
    """Accept the URL formats Render/Neon/Heroku hand out and force the
    psycopg (v3) driver that we install."""
    if not url:
        return url
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class BaseConfig:
    NAME = "base"
    DEBUG = False
    TESTING = False
    DB_ENV_VAR = "DATABASE_URL"
    DEFAULT_DB_URL = None

    @classmethod
    def load(cls):
        max_file, max_request = upload_limits()
        return {
            "ENV_NAME": cls.NAME,
            "DEBUG": cls.DEBUG,
            "TESTING": cls.TESTING,
            "SECRET_KEY": os.environ.get("SECRET_KEY"),
            "SQLALCHEMY_DATABASE_URI": normalize_db_url(
                os.environ.get(cls.DB_ENV_VAR) or cls.DEFAULT_DB_URL
            ),
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "SQLALCHEMY_ENGINE_OPTIONS": engine_options(),
            # one file + a little room for the multipart envelope (see upload_limits())
            "MAX_FILE_SIZE": max_file,
            "MAX_CONTENT_LENGTH": min(max_file + 64 * 1024, max_request),
            # US8: a request carries several files (each still <= MAX_FILE_SIZE)
            "MAX_REQUEST_SIZE": max_request,
            "ON_VERCEL": on_vercel(),
            "SESSION_COOKIE_HTTPONLY": True,
            "SESSION_COOKIE_SAMESITE": "Lax",
            "SESSION_COOKIE_SECURE": False,
            # --- AI ---
            "GEMINI_API_KEY": os.environ.get("GEMINI_API_KEY") or None,
            "GEMINI_MODEL": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
            "AI_CONFIDENCE_THRESHOLD": float(os.environ.get("AI_CONFIDENCE_THRESHOLD", "0.5")),
            # --- University ---
            # Shown on generated form templates. UniFlow is not tied to one university:
            # set the name and the student email domain of yours.
            "UNIVERSITY_NAME": (os.environ.get("UNIVERSITY_NAME") or "UniFlow University").strip(),
            # --- Registration rules ---
            # University mailbox rule for admin-managed student records only.
            # Self-registration accepts any valid email address.
            # Applicants (future students) may use any email.
            "STUDENT_EMAIL_DOMAIN": os.environ.get("STUDENT_EMAIL_DOMAIN", "uniflow.edu").strip().lower().lstrip("@"),
            # --- Email verification (6-digit code) ---
            "VERIFICATION_CODE_TTL_MINUTES": int(os.environ.get("VERIFICATION_CODE_TTL_MINUTES", "15")),
            "VERIFICATION_MAX_ATTEMPTS": int(os.environ.get("VERIFICATION_MAX_ATTEMPTS", "5")),
            "VERIFICATION_RESEND_SECONDS": int(os.environ.get("VERIFICATION_RESEND_SECONDS", "60")),
            # --- Outgoing mail ---
            # MAIL_BACKEND: smtp (real email) | brevo (real email over HTTPS, for hosts that
            # block SMTP) | console (print the email to the server log).
            # Default: smtp when MAIL_SERVER is set, otherwise console.
            "MAIL_BACKEND": (os.environ.get("MAIL_BACKEND") or
                             ("smtp" if os.environ.get("MAIL_SERVER") else "console")).strip().lower(),
            "MAIL_SERVER": os.environ.get("MAIL_SERVER") or None,
            # brevo backend: an API key from Brevo (SMTP & API -> API keys); MAIL_FROM must be
            # a sender address verified in Brevo (Senders -> Add a sender).
            "BREVO_API_KEY": os.environ.get("BREVO_API_KEY") or None,
            "MAIL_PORT": int(os.environ.get("MAIL_PORT", "587")),
            "MAIL_USERNAME": os.environ.get("MAIL_USERNAME") or None,
            "MAIL_PASSWORD": os.environ.get("MAIL_PASSWORD") or None,
            "MAIL_USE_TLS": env_bool("MAIL_USE_TLS", True),
            "MAIL_USE_SSL": env_bool("MAIL_USE_SSL", False),
            "MAIL_FROM": (os.environ.get("MAIL_FROM") or os.environ.get("MAIL_USERNAME")
                          or "UniFlow <no-reply@uniflow.local>"),
            # Never email these domains (and their subdomains): demo accounts and example
            # addresses. Their mail is printed to the server log instead. Empty value = none.
            "MAIL_SUPPRESS_DOMAINS": tuple(
                d.strip().lower().lstrip("@") for d in os.environ.get(
                    "MAIL_SUPPRESS_DOMAINS", "example.com,uniflow.edu").split(",") if d.strip()),
        }

    @classmethod
    def validate(cls, cfg):
        if not cfg["SQLALCHEMY_DATABASE_URI"]:
            raise RuntimeError(
                f"{cls.DB_ENV_VAR} is not set. Copy .env.example to .env "
                "or run the project with `docker compose up`."
            )
        if not cfg["SECRET_KEY"]:
            raise RuntimeError(
                "SECRET_KEY is not set. Put it in .env (see .env.example). "
                "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
            )


class DevelopmentConfig(BaseConfig):
    NAME = "development"
    DEBUG = True


class TestingConfig(BaseConfig):
    NAME = "testing"
    TESTING = True
    DB_ENV_VAR = "TEST_DATABASE_URL"
    DEFAULT_DB_URL = "postgresql+psycopg://uniflow:uniflow@localhost:5432/uniflow_test"

    @classmethod
    def load(cls):
        cfg = super().load()
        cfg["SECRET_KEY"] = "testing-only-secret-key"
        cfg["GEMINI_API_KEY"] = None  # tests are always offline and deterministic
        cfg["MAIL_BACKEND"] = "memory"   # emails are collected in app.extensions["mail_outbox"]
        cfg["MAIL_SUPPRESS_DOMAINS"] = ()
        cfg["STUDENT_EMAIL_DOMAIN"] = "uniflow.edu"
        cfg["VERIFICATION_CODE_TTL_MINUTES"] = 15
        cfg["VERIFICATION_MAX_ATTEMPTS"] = 5
        cfg["VERIFICATION_RESEND_SECONDS"] = 60
        return cfg


class ProductionConfig(BaseConfig):
    NAME = "production"

    @classmethod
    def load(cls):
        cfg = super().load()
        cfg["SESSION_COOKIE_SECURE"] = True
        # In production codes are emailed for real unless MAIL_BACKEND=console is set explicitly.
        if not os.environ.get("MAIL_BACKEND"):
            cfg["MAIL_BACKEND"] = "smtp"
        return cfg

    @classmethod
    def validate(cls, cfg):
        super().validate(cfg)
        key = cfg["SECRET_KEY"]
        if key.lower().startswith(INSECURE_SECRET_PREFIXES) or len(key) < 32:
            raise RuntimeError("SECRET_KEY looks like a development value. Use a random key of 32+ characters.")


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}

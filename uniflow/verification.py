"""Email verification with a 6-digit code.

- A code lives VERIFICATION_CODE_TTL_MINUTES and allows VERIFICATION_MAX_ATTEMPTS tries.
- A new code can be requested every VERIFICATION_RESEND_SECONDS; it replaces the old one.
- Only an HMAC-SHA256 of the code (keyed with SECRET_KEY) is stored in the database.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from flask import current_app

from l10n import _, ngettext

from .extensions import db
from .mailer import MailError, send_mail
from .models import EmailVerification

CODE_RE = re.compile(r"^\d{6}$")


def now_utc():
    return datetime.now(timezone.utc)


def _hash(code, user_id):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"{user_id}:{code}".encode(), hashlib.sha256).hexdigest()


def normalize_code(raw):
    """'123 456' / ' 123456 ' -> '123456'; anything else -> None."""
    if not isinstance(raw, str):
        return None
    code = re.sub(r"[\s-]", "", raw)
    return code if CODE_RE.match(code) else None


def code_is_active(user):
    v = user.verification
    return v is not None and now_utc() <= v.expires_at


def resend_wait_seconds(user):
    """Seconds left before another code may be sent (0 = may send now)."""
    v = user.verification
    if v is None:
        return 0
    elapsed = (now_utc() - v.sent_at).total_seconds()
    left = current_app.config["VERIFICATION_RESEND_SECONDS"] - elapsed
    return max(0, int(left + 0.999))


def issue_code(user):
    """Create or replace the user's code, store its hash and email it.
    The user must already be flushed (has an id). Raises MailError."""
    cfg = current_app.config
    code = f"{secrets.randbelow(10 ** 6):06d}"
    now = now_utc()
    v = user.verification
    # If SMTP fails, preserve the previous code (if any) so a resend never
    # invalidates a code the user already received. A first failed delivery
    # must not create a cooldown that prevents an immediate retry.
    previous = None if v is None else (v.code_hash, v.expires_at, v.attempts, v.sent_at)
    if v is None:
        v = EmailVerification(user=user)
        db.session.add(v)
    v.code_hash = _hash(code, user.id)
    v.expires_at = now + timedelta(minutes=cfg["VERIFICATION_CODE_TTL_MINUTES"])
    v.attempts = 0
    v.sent_at = now
    db.session.commit()

    ttl = cfg["VERIFICATION_CODE_TTL_MINUTES"]
    body = (
        _("Hello, %(name)s!", name=user.full_name) + "\n\n"
        + _("Your UniFlow verification code is: %(code)s", code=code) + "\n\n"
        + _("Enter it on the confirmation page to activate your account. The code is valid for %(minutes)s minutes.",
            minutes=ttl) + "\n\n"
        + _("If you did not create a UniFlow account, just ignore this email - the account will not be activated "
            "without the code.") + "\n\n"
        + _("- UniFlow, university document assistant")
    )
    try:
        send_mail(user.email, _("Your UniFlow email verification code"), body, meta={"code": code})
    except MailError:
        # The provisional code was committed before SMTP to avoid emailing
        # a code which is not yet in the database. Undo it on delivery failure.
        # A newly created account remains unverified and can retry immediately.
        db.session.rollback()
        if previous is None:
            db.session.delete(v)
        else:
            v.code_hash, v.expires_at, v.attempts, v.sent_at = previous
        db.session.commit()
        raise
    return code


def check_code(user, code):
    """Return (ok, error_message, http_status). On success the email is marked
    verified and the code is deleted."""
    cfg = current_app.config
    max_attempts = cfg["VERIFICATION_MAX_ATTEMPTS"]
    # Lock the code row: parallel guesses must not slip past the attempt limit.
    v = (EmailVerification.query.filter_by(user_id=user.id)
         .populate_existing().with_for_update().first())
    if v is None:
        return False, _("There is no active code. Request a new one."), 400
    if v.attempts >= max_attempts:
        return False, _("Too many incorrect attempts. Request a new code."), 429
    if now_utc() > v.expires_at:
        return False, _("This code has expired. Request a new one."), 400

    if not hmac.compare_digest(v.code_hash, _hash(code, user.id)):
        v.attempts += 1
        db.session.commit()
        left = max_attempts - v.attempts
        if left <= 0:
            return False, _("Too many incorrect attempts. Request a new code."), 429
        return False, ngettext("Incorrect code. %(num)d attempt left.", "Incorrect code. %(num)d attempts left.", left), 400

    user.email_verified_at = now_utc()
    db.session.delete(v)
    db.session.commit()
    return True, None, 200

"""Outgoing email.

Backends (config MAIL_BACKEND):
  smtp    - real email through MAIL_SERVER (Gmail, Outlook, Mailtrap, ...)
  brevo   - real email through the Brevo HTTPS API (BREVO_API_KEY): for hosts that block
            or throttle SMTP ports; MAIL_FROM must be a sender verified in Brevo
  console - the email is printed to the server log (local development without SMTP)
  memory  - the email is appended to app.extensions["mail_outbox"] (tests)
"""
import json
import re
import smtplib
import urllib.error
import urllib.request
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

from flask import current_app


class MailError(Exception):
    """The email could not be sent."""


_SENDER_RE = re.compile(r"^(?P<name>.*?)\s*<?(?P<addr>[^\s<>\"']+@[^\s<>\"']+)>?$")


def format_sender(value):
    """MAIL_FROM -> a valid From header.

    Accepts "UniFlow <a@b.com>", "a@b.com" and the common mistake
    "UniFlow a@b.com" (no angle brackets), which SMTP servers reject."""
    value = (value or "").strip().strip("\"'").strip()
    name, addr = parseaddr(value)
    if addr and "@" in addr and " " not in addr:
        return formataddr((name, addr))
    m = _SENDER_RE.match(value)
    if m:
        return formataddr((m.group("name").strip().strip("\"'"), m.group("addr")))
    return value


def smtp_password(value):
    """Gmail shows App Passwords as 'abcd efgh ijkl mnop'; spaces are not part of it."""
    return re.sub(r"\s+", "", value or "")


def is_suppressed(to, domains=None):
    """True for an address in MAIL_SUPPRESS_DOMAINS (or a subdomain): demo accounts,
    example.com. Their mail goes to the log, so no real mailbox is ever written to."""
    if domains is None:
        domains = current_app.config.get("MAIL_SUPPRESS_DOMAINS") or ()
    host = (to or "").rsplit("@", 1)[-1].strip().lower()
    return any(host == d or host.endswith("." + d) for d in domains)


def _print(to, subject, body, why):
    print("\n" + "=" * 60
          + f"\n EMAIL ({why} - not really sent)"
          + f"\n To: {to}\n Subject: {subject}\n\n{body}\n"
          + "=" * 60 + "\n", flush=True)


def send_mail(to, subject, body, meta=None):
    """Send (or print / collect) one email. Returns False when the address is a
    suppressed demo address (printed to the log instead), True otherwise."""
    cfg = current_app.config
    backend = cfg.get("MAIL_BACKEND", "console")

    if backend == "memory":
        current_app.extensions.setdefault("mail_outbox", []).append(
            {"to": to, "subject": subject, "body": body, **(meta or {})})
        return True

    if is_suppressed(to):
        _print(to, subject, body, "demo address")
        return False

    if backend == "console":
        _print(to, subject, body, "console backend")
        return True

    if backend == "brevo":
        return _send_brevo(to, subject, body)

    if backend != "smtp":
        raise MailError(f"Unknown MAIL_BACKEND '{backend}'.")
    if not cfg.get("MAIL_SERVER"):
        current_app.logger.error("MAIL_SERVER is not configured; cannot send email to %s", to)
        raise MailError("MAIL_SERVER is not configured.")
    if not cfg.get("MAIL_USERNAME") or not cfg.get("MAIL_PASSWORD"):
        raise MailError("MAIL_USERNAME and MAIL_PASSWORD are required for SMTP sending.")
    if not cfg.get("MAIL_USE_SSL") and not cfg.get("MAIL_USE_TLS"):
        raise MailError("Enable MAIL_USE_TLS or MAIL_USE_SSL to protect SMTP credentials.")
    from_addr = format_sender(cfg.get("MAIL_FROM"))
    if not parseaddr(from_addr)[1]:
        raise MailError("MAIL_FROM must contain a valid email address.")

    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    host, port = cfg["MAIL_SERVER"], cfg["MAIL_PORT"]
    context = ssl.create_default_context()
    try:
        if cfg.get("MAIL_USE_SSL"):
            smtp = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
        else:
            smtp = smtplib.SMTP(host, port, timeout=15)
        with smtp:
            if not cfg.get("MAIL_USE_SSL") and cfg.get("MAIL_USE_TLS"):
                smtp.starttls(context=context)
            if cfg.get("MAIL_USERNAME"):
                smtp.login(cfg["MAIL_USERNAME"], smtp_password(cfg.get("MAIL_PASSWORD")))
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        current_app.logger.error(
            "SMTP login failed for %s (%s). For Gmail, MAIL_PASSWORD must be a 16-letter "
            "App Password (Google Account -> Security -> 2-Step Verification -> App passwords), "
            "not the normal account password.", cfg.get("MAIL_USERNAME"), exc)
        raise MailError("SMTP authentication failed.") from exc
    except (smtplib.SMTPException, OSError) as exc:
        current_app.logger.exception("Sending email to %s failed", to)
        raise MailError(str(exc)) from exc
    return True


BREVO_URL = "https://api.brevo.com/v3/smtp/email"


def _send_brevo(to, subject, body):
    """One transactional email through Brevo's HTTPS API (port 443 only)."""
    cfg = current_app.config
    key = cfg.get("BREVO_API_KEY")
    if not key:
        raise MailError("BREVO_API_KEY is required for MAIL_BACKEND=brevo.")
    name, addr = parseaddr(format_sender(cfg.get("MAIL_FROM")))
    if not addr:
        raise MailError("MAIL_FROM must contain a valid email address.")
    payload = {"sender": {"email": addr, **({"name": name} if name else {})},
               "to": [{"email": to}], "subject": subject, "textContent": body}
    req = urllib.request.Request(
        BREVO_URL, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"api-key": key, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status >= 300:
                raise MailError(f"Brevo answered HTTP {resp.status}.")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        current_app.logger.error("Brevo rejected the email to %s: HTTP %s %s", to, exc.code, detail)
        raise MailError(f"Brevo answered HTTP {exc.code}.") from exc
    except (urllib.error.URLError, OSError) as exc:
        current_app.logger.exception("Sending email to %s through Brevo failed", to)
        raise MailError(str(exc)) from exc
    return True

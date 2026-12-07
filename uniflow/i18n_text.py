"""Texts that are stored in English and shown in the reader's language.

Some texts are written once and kept: why a request went to an office (requests.routing_reason,
from ai/routing.py), notes in the request history ("Forwarded from ... to the ..."), the form
check kept for the office (requests.check_summary, from ai/form_check.py). They stay in English in
the database, so a student and an office worker who use different languages both read them in
their own, and old requests are translated too. These functions recognise the known sentences and
rebuild them with _(); anything they do not recognise (a note typed by a person) is shown as is.

Also the labels shown for codes kept in the database (statuses, document types, categories)."""
import re

from l10n import N_, _

from ai.schema import TYPE_LABELS
from .knowledge_data import CATEGORIES
from .models import DocumentStatus, RequestStatus

STATUS_LABELS = {
    RequestStatus.submitted: N_("Submitted"),
    RequestStatus.in_review: N_("In review"),
    RequestStatus.needs_info: N_("Needs information"),
    RequestStatus.approved: N_("Approved"),
    RequestStatus.rejected: N_("Rejected"),
    RequestStatus.withdrawn: N_("Withdrawn"),
}
DOCUMENT_STATUS_LABELS = {
    DocumentStatus.uploaded: N_("Uploaded"),
    DocumentStatus.processed: N_("Processed"),
    DocumentStatus.failed: N_("Unreadable"),
}
CONFIDENCE_LABELS = (N_("high"), N_("medium"), N_("low"))
# Fields read from documents (ai/schema.py FIELD_SCHEMAS)
FIELD_LABELS = {
    "full_name": N_("Full name"), "issuer": N_("Issuer"), "issue_date": N_("Issue date"),
    "document_number": N_("Document number"), "purpose": N_("Purpose"), "student_id": N_("Student ID"),
    "faculty": N_("Faculty"), "request_subject": N_("Request subject"), "date": N_("Date"),
    "addressee": N_("Addressee"), "program": N_("Program"), "gpa": N_("GPA"), "date_of_birth": N_("Date of birth"),
    "expiry_date": N_("Expiry date"), "department": N_("Department"), "form_number": N_("Form number"),
    "approved_by": N_("Approved by"),
}


def field_label(name):
    label = FIELD_LABELS.get(name)
    return _(label) if label else name.replace("_", " ").capitalize()


def tr(value):
    """Translate a value kept in English (an office name, a form title, a label). Returns a plain
    string, so Jinja still escapes it: never use _() for data, it marks the text as safe HTML."""
    return _(value) if isinstance(value, str) and value else value


def status_label(status):
    key = status if isinstance(status, RequestStatus) else RequestStatus(status)
    return _(STATUS_LABELS[key])


def document_status_label(status):
    key = status if isinstance(status, DocumentStatus) else DocumentStatus(status)
    return _(DOCUMENT_STATUS_LABELS[key])


def doc_type_label(doc_type):
    return _(TYPE_LABELS.get(doc_type, doc_type)) if doc_type else None


def category_label(category):
    return _(CATEGORIES.get(category, category)) if category else category


def attachment_label(label):
    return tr(label)


_SCAN_PREFIX = "No text layer — the document is a scan or a photo. "


def document_error(text):
    """A processing message kept with a document (uniflow/files.py, services.py, ai/vision.py)."""
    if not text:
        return text
    if text.startswith(_SCAN_PREFIX):
        return _("No text layer — the document is a scan or a photo.") + " " + tr(text[len(_SCAN_PREFIX):])
    return tr(text)


# ---------------------------------------------------------------------------
# Why a request went to an office (ai/routing.py writes these sentences)
# ---------------------------------------------------------------------------
_DEAN = "the dean's office"


def _offices(text):
    """'Registrar's Office, the dean's office' -> translated, same order."""
    return ", ".join(_("the dean's office") if part == _DEAN else _(part) for part in text.split(", "))


def _how(text, staff):
    m = re.fullmatch(r"the request mentions: (.+)", text)
    if m:
        return _("the request mentions: %(words)s", words=m.group(1))
    m = re.fullmatch(r"the request is about: (.+)", text)
    if m:
        return _("the request is about: %(words)s", words=m.group(1))
    if text == "this request is handled by the dean's office":
        return _("this request is handled by the dean's office")
    return None


def routing_reason(text, staff=False):
    """requests.routing_reason in the current language. staff=True speaks about "the student"."""
    if not text:
        return text
    if text == "the office responsible for this form":
        return _("the office responsible for this form")
    if text == "the dean's office of your faculty":
        return _("the dean's office of the student's faculty") if staff else _("the dean's office of your faculty")
    m = re.fullmatch(r"the office for (.+) requests", text)
    if m:
        return _("the office for %(category)s requests", category=category_label(m.group(1)).lower())
    m = re.fullmatch(r"(.+), but the faculty is not filled in the profile: the (.+) will send it to the right dean's office",
                     text)
    if m and _how(m.group(1), staff):
        msg = (N_("%(how)s, but the faculty is not filled in the student's profile: the %(office)s will send it to "
                  "the right dean's office") if staff else
               N_("%(how)s, but the faculty is not filled in the profile: the %(office)s will send it to the right "
                  "dean's office"))
        return _(msg, how=_how(m.group(1), staff), office=_(m.group(2)))
    m = re.fullmatch(r"the request is about several offices \((.+)\): the (.+) will send it to the right one", text)
    if m:
        return _("the request is about several offices (%(offices)s): the %(office)s will send it to the right one",
                 offices=_offices(m.group(1)), office=_(m.group(2)))
    m = re.fullmatch(r"no rule matched: the (.+) will send it to the right office", text)
    if m:
        return _("no rule matched: the %(office)s will send it to the right office", office=_(m.group(1)))
    m = re.fullmatch(r"(.+) \(the dean's office of your faculty\)", text)
    if m and _how(m.group(1), staff):
        where = _("the dean's office of the student's faculty") if staff else _("the dean's office of your faculty")
        return f"{_how(m.group(1), staff)} ({where})"
    if _how(text, staff):
        return _how(text, staff)
    m = re.fullmatch(r"forwarded by staff(?:: (.+))?", text, flags=re.S)
    if m:
        return _("forwarded by staff: %(note)s", note=m.group(1)) if m.group(1) else _("forwarded by staff")
    return text


# ---------------------------------------------------------------------------
# Request history notes written by UniFlow (uniflow/notifications.py)
# ---------------------------------------------------------------------------
def history_note(text):
    if not text:
        return text
    m = re.fullmatch(r"Forwarded from (.+?) to the (.+?)\.(?: (.+))?", text, flags=re.S)
    if m:
        out = _("Forwarded from %(old)s to the %(new)s.", old=_(m.group(1)), new=_(m.group(2)))
        return out + (" " + history_note(m.group(3)) if m.group(3) else "")
    m = re.fullmatch(r"(?:(.+) )?Added (\d+) files?\.", text, flags=re.S)
    if m:
        from l10n import ngettext
        added = ngettext("Added %(num)d file.", "Added %(num)d files.", int(m.group(2)))
        return (m.group(1) + " " if m.group(1) else "") + added
    return text


# ---------------------------------------------------------------------------
# Form check messages (ai/form_check.py)
# ---------------------------------------------------------------------------
_FIELD_PROBLEMS = [
    (r"(.+): “(.*)” is not a valid email address\.", N_("%(field)s: “%(value)s” is not a valid email address.")),
    (r"(.+): enter the full phone number \(at least 10 digits\)\.", N_("%(field)s: enter the full phone number (at least 10 digits).")),
    (r"(.+): enter your student ID number\.", N_("%(field)s: enter your student ID number.")),
    (r"(.+): write the date as DD\.MM\.YYYY\.", N_("%(field)s: write the date as DD.MM.YYYY.")),
    (r"(.+): enter a number of copies from 1 to 20\.", N_("%(field)s: enter a number of copies from 1 to 20.")),
]
_FIXED = (
    N_("The completed form could not be read (scan or photo), so its fields were not checked. Make sure every field "
       "is filled in and the form is signed."),
    N_("The form does not seem to be signed. Sign it before you submit, or the office may return it."),
)


def check_message(text):
    """An issue or warning of the form check in the current language."""
    if not text:
        return text
    if text in _FIXED:
        return _(text)
    for pattern, msg in _FIELD_PROBLEMS:
        m = re.fullmatch(pattern, text, flags=re.S)
        if m:
            values = {"field": _(m.group(1))}
            if "%(value)s" in msg:
                values["value"] = m.group(2)
            return _(msg, **values)
    m = re.fullmatch(r"Attach: (.+)\.", text, flags=re.S)
    if m:
        return _("Attach: %(item)s.", item=tr(m.group(1)))
    m = re.fullmatch(r"“(.+)” is empty\.", text)
    if m:
        return _("“%(field)s” is empty.", field=_(m.group(1)))
    m = re.fullmatch(r"“(.+)” is missing from the form\.", text)
    if m:
        return _("“%(field)s” is missing from the form.", field=_(m.group(1)))
    m = re.fullmatch(r"The attached file is the template of another form \((.+)\), not “(.+)”\.", text, flags=re.S)
    if m:
        return _("The attached file is the template of another form (%(code)s), not “%(title)s”.", code=m.group(1),
                 title=_(m.group(2)))
    m = re.fullmatch(r"This file does not look like the UniFlow template of this form, so its fields were not checked "
                     r"automatically\. Make sure it contains: (.+)\.", text, flags=re.S)
    if m:
        return _("This file does not look like the UniFlow template of this form, so its fields were not checked "
                 "automatically. Make sure it contains: %(fields)s.",
                 fields=", ".join(_(x) for x in m.group(1).split(", ")))
    m = re.fullmatch(r"The name on the form \(“(.*)”\) differs from your account name \(“(.*)”\)\.", text, flags=re.S)
    if m:
        return _("The name on the form (“%(name)s”) differs from your account name (“%(account)s”).",
                 name=m.group(1), account=m.group(2))
    return text


def translate_check(result):
    """A copy of a form check result ({"issues", "warnings", "fields"}) for the reader."""
    if not isinstance(result, dict):
        return result
    out = dict(result)
    out["issues"] = [dict(i, message=check_message(i.get("message"))) for i in result.get("issues") or []]
    out["warnings"] = [check_message(w) for w in result.get("warnings") or []]
    return out

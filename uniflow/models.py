"""Database schema (PostgreSQL). Keep in sync with migrations/versions/."""
import enum
import uuid

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import deferred

from ai.schema import DOC_TYPES
from .extensions import db


class UserRole(str, enum.Enum):
    student = "student"
    applicant = "applicant"
    staff = "staff"
    admin = "admin"


SELF_REGISTER_ROLES = (UserRole.student.value, UserRole.applicant.value)


class DocumentStatus(str, enum.Enum):
    uploaded = "uploaded"
    processed = "processed"
    failed = "failed"


class FieldState(str, enum.Enum):
    ok = "ok"
    missing = "missing"
    unclear = "unclear"
    corrected = "corrected"


class AIMethod(str, enum.Enum):
    rules = "rules"
    llm = "llm"


# Enum types are bound to the metadata, so a type shared by several tables
# (ai_method) is created once by create_all() / dropped once by drop_all().
user_role_enum = db.Enum(UserRole, name="user_role", metadata=db.metadata)
document_status_enum = db.Enum(DocumentStatus, name="document_status", metadata=db.metadata)
field_state_enum = db.Enum(FieldState, name="field_state", metadata=db.metadata)
ai_method_enum = db.Enum(AIMethod, name="ai_method", metadata=db.metadata)

DOC_TYPES_SQL = ", ".join(f"'{t}'" for t in DOC_TYPES)


class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        db.CheckConstraint("email = lower(email)", name="ck_users_email_lower"),
        db.CheckConstraint("year_of_study IS NULL OR year_of_study BETWEEN 1 AND 7", name="ck_users_year_of_study"),
        db.CheckConstraint("language IS NULL OR language IN ('en', 'ru', 'kk')", name="ck_users_language"),
        db.Index("ix_users_email", "email", unique=True),
    )

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
                   server_default=text("gen_random_uuid()"))
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(254), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(user_role_enum, nullable=False, default=UserRole.student)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())
    # NULL until the user enters the code sent to the mailbox; such accounts cannot log in.
    email_verified_at = db.Column(db.DateTime(timezone=True))
    # NULL until the user finishes (or skips) the welcome tour.
    onboarded_at = db.Column(db.DateTime(timezone=True))

    # Student profile: entered once, used to autofill form templates (US6) and
    # to check the name on uploaded documents (document checklist).
    student_id = db.Column(db.String(20))
    faculty = db.Column(db.String(120))
    program = db.Column(db.String(120))
    year_of_study = db.Column(db.SmallInteger)
    phone = db.Column(db.String(30))
    # Document checklist: the goal the user picked last (key from uniflow/checklist_data.py)
    checklist_goal = db.Column(db.String(40))
    # {goal_key: {item_key: document_id}} — documents picked by hand in the checklist
    checklist_choices = db.Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    # Staff only: the office this person works in. They see and process only the
    # requests routed to it; the Advising Desk (DESK) sees every request and
    # forwards it to the right office. NULL = no office yet: sees no requests.
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id", ondelete="SET NULL"))
    # Staff/admin only: position shown on the profile and to colleagues, e.g. "Registrar officer".
    job_title = db.Column(db.String(120))
    # Account lifecycle (migration 0015). A deactivated account cannot log in, its open
    # sessions end on the next request, and it gets no office notifications.
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=text("true"))
    # Set when an administrator chose the password (new account or reset): the user must
    # pick their own before using UniFlow.
    must_change_password = db.Column(db.Boolean, nullable=False, default=False, server_default=text("false"))
    last_login_at = db.Column(db.DateTime(timezone=True))
    # Interface language the person chose (en / ru / kk, see l10n); NULL = not chosen yet.
    # Notifications and emails to this person are written in it.
    language = db.Column(db.String(5))

    department = db.relationship("Department")

    documents = db.relationship("Document", back_populates="user",
                                cascade="all, delete-orphan", passive_deletes=True)
    verification = db.relationship("EmailVerification", back_populates="user", uselist=False,
                                   cascade="all, delete-orphan", passive_deletes=True)

    @property
    def is_verified(self):
        return self.email_verified_at is not None

    @property
    def is_staff_member(self):
        """Staff and administrators: the office side of UniFlow."""
        return self.role in (UserRole.staff, UserRole.admin)

    def to_dict(self):
        return {
            "id": str(self.id),
            "full_name": self.full_name,
            "email": self.email,
            "role": self.role.value,
            "email_verified": self.is_verified,
            "onboarded": self.onboarded_at is not None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "profile": self.profile_dict(),
            "profile_complete": self.profile_complete,
        }

    PROFILE_FIELDS = ("student_id", "faculty", "program", "year_of_study", "phone")

    def profile_dict(self):
        return {f: getattr(self, f) for f in self.PROFILE_FIELDS}

    @property
    def profile_complete(self):
        """Applicants have no student ID / faculty yet: only the phone is needed."""
        if self.role == UserRole.applicant:
            return bool(self.phone)
        return all(getattr(self, f) for f in self.PROFILE_FIELDS)


class EmailVerification(db.Model):
    """One active 6-digit code per user. Only an HMAC of the code is stored."""
    __tablename__ = "email_verifications"
    __table_args__ = (
        db.UniqueConstraint("user_id", name="uq_email_verifications_user_id"),
        db.CheckConstraint("attempts >= 0", name="ck_email_verifications_attempts"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    code_hash = db.Column(db.String(64), nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    sent_at = db.Column(db.DateTime(timezone=True), nullable=False)

    user = db.relationship("User", back_populates="verification")


class Department(db.Model):
    """A university office (seeded, see uniflow/cli.py). A dean's office has a
    faculty: it serves only the students of that faculty."""
    __tablename__ = "departments"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    code = db.Column(db.String(20), nullable=False, unique=True)
    faculty = db.Column(db.String(120))


class Document(db.Model):
    __tablename__ = "documents"
    __table_args__ = (
        db.CheckConstraint("size_bytes > 0", name="ck_documents_size_positive"),
        db.CheckConstraint("file_ext IN ('pdf', 'docx', 'jpg', 'png')", name="ck_documents_file_ext"),
        db.CheckConstraint("text_source IS NULL OR text_source IN ('file', 'vision')",
                           name="ck_documents_text_source"),
        db.Index("ix_documents_user_id", "user_id"),
    )

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
                   server_default=text("gen_random_uuid()"))
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    mime_type = db.Column(db.String(100), nullable=False)
    file_ext = db.Column(db.String(10), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    # The original file lives in the database (BYTEA). Deferred: lists never load it.
    file_data = deferred(db.Column(db.LargeBinary, nullable=False))
    status = db.Column(document_status_enum, nullable=False, default=DocumentStatus.uploaded)
    error_message = db.Column(db.Text)
    extracted_text = deferred(db.Column(db.Text))
    # "file": text layer of a PDF/DOCX; "vision": read from a scan/photo by Gemini Vision
    text_source = db.Column(db.String(10))
    reviewed_at = db.Column(db.DateTime(timezone=True))
    uploaded_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    user = db.relationship("User", back_populates="documents")
    classification = db.relationship("DocumentClassification", back_populates="document", uselist=False,
                                     cascade="all, delete-orphan", passive_deletes=True)
    fields = db.relationship("ExtractedField", back_populates="document", order_by="ExtractedField.id",
                             cascade="all, delete-orphan", passive_deletes=True)
    summary = db.relationship("DocumentSummary", back_populates="document", uselist=False,
                              cascade="all, delete-orphan", passive_deletes=True)


class DocumentClassification(db.Model):
    __tablename__ = "document_classifications"
    __table_args__ = (
        db.UniqueConstraint("document_id", name="uq_document_classifications_document_id"),
        db.CheckConstraint(f"doc_type IN ({DOC_TYPES_SQL})", name="ck_document_classifications_doc_type"),
        db.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_document_classifications_confidence"),
    )

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(UUID(as_uuid=True), db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    doc_type = db.Column(db.String(32), nullable=False)
    confidence = db.Column(db.Float, nullable=False)
    method = db.Column(ai_method_enum, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    document = db.relationship("Document", back_populates="classification")


class ExtractedField(db.Model):
    __tablename__ = "extracted_fields"
    __table_args__ = (
        db.UniqueConstraint("document_id", "field_name", name="uq_extracted_fields_document_field"),
        # US4: a missing field can never carry a value -> nothing can be invented
        db.CheckConstraint("state <> 'missing' OR value IS NULL", name="ck_extracted_fields_missing_is_null"),
    )

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(UUID(as_uuid=True), db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    field_name = db.Column(db.String(64), nullable=False)
    value = db.Column(db.Text)
    state = db.Column(field_state_enum, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now(),
                           onupdate=func.now())

    document = db.relationship("Document", back_populates="fields")

    def to_dict(self):
        return {"name": self.field_name, "value": self.value, "state": self.state.value}


class DocumentSummary(db.Model):
    __tablename__ = "document_summaries"
    __table_args__ = (
        db.UniqueConstraint("document_id", name="uq_document_summaries_document_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(UUID(as_uuid=True), db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    bullets = db.Column(JSONB, nullable=False)
    method = db.Column(ai_method_enum, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    document = db.relationship("Document", back_populates="summary")

    def to_dict(self):
        return {
            "bullets": self.bullets,
            "method": self.method.value,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


# ---------------------------------------------------------------------------
# US6: forms catalogue and procedures knowledge base (used by US15 search)
# ---------------------------------------------------------------------------
class UniversityForm(db.Model):
    """A university form a student can download (task 1 of US6).
    Filled by `flask seed` from uniflow/knowledge_data.py."""
    __tablename__ = "university_forms"
    __table_args__ = (
        # a form submitted through UniFlow must be reachable: an external link or a stored file
        db.CheckConstraint("url IS NOT NULL OR file_data IS NOT NULL OR submission_method <> 'uniflow'",
                           name="ck_university_forms_link_or_file"),
        db.CheckConstraint("submission_method IN ('uniflow', 'university_portal', 'external_form')",
                           name="ck_university_forms_submission_method"),
        db.CheckConstraint("processing_days BETWEEN 1 AND 30", name="ck_university_forms_processing_days"),
        db.CheckConstraint("(file_data IS NULL) = (file_name IS NULL)", name="ck_university_forms_file_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(40), nullable=False)
    keywords = db.Column(JSONB, nullable=False, default=list)
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id", ondelete="SET NULL"))
    url = db.Column(db.String(500))
    file_name = db.Column(db.String(255))
    file_mime = db.Column(db.String(100))
    file_data = deferred(db.Column(db.LargeBinary))
    # US8: supporting documents a request for this form must include, besides the
    # completed form itself: [{"key": "id_copy", "label": "Copy of your ID card"}, ...]
    required_documents = db.Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    # US9: the fill-in lines of the template (besides the common header and the date)
    fields = db.Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    # where the form is submitted: here ("uniflow"), in the university portal or an external online form
    submission_method = db.Column(db.String(20), nullable=False, default="uniflow",
                                  server_default=text("'uniflow'"))
    deadline = db.Column(db.Text)   # short published rule shown on the card, e.g. "within 3 working days"
    # periods when the form is accepted: [{"label", "opens", "closes"}] (ISO dates); [] = always
    windows = db.Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    # working days the office has to answer a request for this form
    processing_days = db.Column(db.SmallInteger, nullable=False, default=5, server_default=text("5"))
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=text("true"))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now(),
                           onupdate=func.now())

    department = db.relationship("Department")

    @property
    def submitted_here(self):
        return self.submission_method == "uniflow"


class FaqEntry(db.Model):
    """A question and answer about a university procedure (task 4 of US6).
    `form_codes` links the answer to the forms it mentions."""
    __tablename__ = "faq_entries"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    category = db.Column(db.String(40), nullable=False)
    question = db.Column(db.Text, nullable=False)
    answer = db.Column(db.Text, nullable=False)
    keywords = db.Column(JSONB, nullable=False, default=list)
    form_codes = db.Column(JSONB, nullable=False, default=list)
    # US7: what to bring and what to do — shown as two lists under every answer
    documents = db.Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    steps = db.Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=text("true"))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now(),
                           onupdate=func.now())

    def as_search_item(self):
        return {"code": self.code, "category": self.category, "question": self.question,
                "answer": self.answer, "keywords": self.keywords or [],
                "documents": self.documents or [], "steps": self.steps or []}


# ---------------------------------------------------------------------------
# US8: requests (a completed form + supporting documents sent to an office)
# ---------------------------------------------------------------------------
class RequestStatus(str, enum.Enum):
    """US8 creates requests as `submitted`; the other statuses are used by
    US10 (notifications) and US13 (staff processing)."""
    submitted = "submitted"
    in_review = "in_review"
    needs_info = "needs_info"
    approved = "approved"
    rejected = "rejected"
    withdrawn = "withdrawn"   # the student took the request back


request_status_enum = db.Enum(RequestStatus, name="request_status", metadata=db.metadata)
request_number_seq = db.Sequence("request_number_seq", metadata=db.metadata)

ATTACHMENT_EXTS = ("pdf", "docx", "jpg", "png")
ATTACHMENT_EXTS_SQL = ", ".join(f"'{e}'" for e in ATTACHMENT_EXTS)


class Request(db.Model):
    __tablename__ = "requests"
    __table_args__ = (
        db.CheckConstraint("char_length(comment) <= 1000", name="ck_requests_comment_length"),
        db.Index("ix_requests_user_submitted", "user_id", "submitted_at"),
        db.CheckConstraint("routing_confidence IS NULL OR routing_confidence IN ('high', 'medium', 'low')",
                           name="ck_requests_routing_confidence"),
    )

    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
                   server_default=text("gen_random_uuid()"))
    # Human-readable number shown to the student ("REQ-000042").
    number = db.Column(db.BigInteger, request_number_seq, nullable=False, unique=True,
                       server_default=request_number_seq.next_value())
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    form_id = db.Column(db.Integer, db.ForeignKey("university_forms.id", ondelete="SET NULL"))
    # Snapshot: the request still reads correctly if the form is renamed or removed.
    form_code = db.Column(db.String(40), nullable=False)
    form_title = db.Column(db.String(200), nullable=False)
    # US11: chosen automatically by the routing rules when the request is submitted.
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id", ondelete="SET NULL"))
    routing_rule_id = db.Column(db.Integer, db.ForeignKey("routing_rules.id", ondelete="SET NULL"))
    # The staff member handling the request inside the office ("Take it"). Cleared when the
    # request is forwarded to another office. Never shown to the student.
    assigned_to_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    routing_reason = db.Column(db.String(300))
    # how sure the router was: "high" (the form's own office), "medium", "low" (one word, several
    # offices or no rule: then the Advising Desk checks it)
    routing_confidence = db.Column(db.String(10))
    # the student's faculty when the request was submitted: a later change of the
    # profile does not move old requests between dean's offices
    faculty = db.Column(db.String(120))
    status = db.Column(request_status_enum, nullable=False, default=RequestStatus.submitted)
    comment = db.Column(db.Text)
    # Deadlines (uniflow/deadlines.py): the office answers by due_date (working days of the form);
    # while it waits for the student (needs_info) due_date is empty and the student answers by reply_by.
    due_date = db.Column(db.Date)
    reply_by = db.Column(db.Date)
    reminders_sent = db.Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    # US9 result kept for the office: {"fields": {label: value}, "warnings": [...], "readable": bool}
    check_summary = db.Column(JSONB)
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now(),
                           onupdate=func.now())

    form = db.relationship("UniversityForm")
    department = db.relationship("Department")
    routing_rule = db.relationship("RoutingRule")
    assignee = db.relationship("User", foreign_keys=[assigned_to_id])
    history = db.relationship("RequestStatusChange", back_populates="request",
                              order_by="RequestStatusChange.id", cascade="all, delete-orphan", passive_deletes=True)
    attachments = db.relationship("RequestAttachment", back_populates="request", order_by="RequestAttachment.id",
                                  cascade="all, delete-orphan", passive_deletes=True)

    @property
    def display_number(self):
        return f"REQ-{self.number:06d}" if self.number is not None else None


class RequestAttachment(db.Model):
    """One file of a request: the completed form (slot "form"), a required
    supporting document (slot = its key) or an optional extra file (slot
    "extra"). The bytes are copied into the row, so the request does not
    change if the user later deletes the source document."""
    __tablename__ = "request_attachments"
    __table_args__ = (
        db.CheckConstraint("size_bytes > 0", name="ck_request_attachments_size_positive"),
        db.CheckConstraint(f"file_ext IN ({ATTACHMENT_EXTS_SQL})", name="ck_request_attachments_file_ext"),
        # one file per required slot; any number of extras
        db.Index("uq_request_attachments_slot", "request_id", "slot", unique=True,
                 postgresql_where=text("slot <> 'extra'")),
    )

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(UUID(as_uuid=True), db.ForeignKey("requests.id", ondelete="CASCADE"), nullable=False)
    slot = db.Column(db.String(40), nullable=False)
    label = db.Column(db.String(200), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    mime_type = db.Column(db.String(100), nullable=False)
    file_ext = db.Column(db.String(10), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    file_data = deferred(db.Column(db.LargeBinary, nullable=False))
    source_document_id = db.Column(UUID(as_uuid=True), db.ForeignKey("documents.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    request = db.relationship("Request", back_populates="attachments")


# ---------------------------------------------------------------------------
# US11: routing rules (edited by administrators in US14)
# ---------------------------------------------------------------------------
STUDENT_DEAN = "STUDENT_DEAN"     # rule target: the dean's office of the student's faculty
STUDENT_DEAN_LABEL = "Dean's Office of the student's faculty"


class RoutingRule(db.Model):
    __tablename__ = "routing_rules"
    __table_args__ = (
        db.CheckConstraint("form_code IS NOT NULL OR category IS NOT NULL OR jsonb_array_length(keywords) > 0",
                           name="ck_routing_rules_has_condition"),
        # a rule sends requests either to one office or to the dean's office of the student's faculty
        db.CheckConstraint("(department_id IS NOT NULL) <> to_student_dean", name="ck_routing_rules_one_target"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    priority = db.Column(db.Integer, nullable=False, default=100)
    form_code = db.Column(db.String(40))
    category = db.Column(db.String(30))
    keywords = db.Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id", ondelete="CASCADE"))
    to_student_dean = db.Column(db.Boolean, nullable=False, default=False, server_default=text("false"))
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=text("true"))
    # Provided by the seed (uniflow/knowledge_data.py): `flask seed` keeps it up to date ...
    is_default = db.Column(db.Boolean, nullable=False, default=False, server_default=text("false"))
    # ... unless an administrator saved it in the rule editor.
    customized = db.Column(db.Boolean, nullable=False, default=False, server_default=text("false"))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now(),
                           onupdate=func.now())

    department = db.relationship("Department")

    @property
    def target_code(self):
        return STUDENT_DEAN if self.to_student_dean else (self.department.code if self.department else None)

    @property
    def target_name(self):
        return STUDENT_DEAN_LABEL if self.to_student_dean else (self.department.name if self.department else "—")

    def as_rule(self):
        return {"id": self.id, "name": self.name, "priority": self.priority, "form_code": self.form_code,
                "category": self.category, "keywords": self.keywords or [],
                "department": self.target_code, "active": self.is_active}


# ---------------------------------------------------------------------------
# US10: status history and notifications
# ---------------------------------------------------------------------------
HISTORY_EVENTS = ("status", "reply", "forwarded")


class RequestStatusChange(db.Model):
    """One entry of a request's history.
    event = "status":    an office (or the submission) changed the status;
            "reply":     the student answered a needs_info request (note = their message);
            "forwarded": staff sent the request to another office (status unchanged)."""
    __tablename__ = "request_status_changes"
    __table_args__ = (
        db.CheckConstraint("event IN ('status', 'reply', 'forwarded')", name="ck_request_status_changes_event"),
    )

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(UUID(as_uuid=True), db.ForeignKey("requests.id", ondelete="CASCADE"), nullable=False,
                           index=True)
    old_status = db.Column(request_status_enum)          # NULL for the first entry (submission)
    new_status = db.Column(request_status_enum, nullable=False)
    note = db.Column(db.Text)
    event = db.Column(db.String(20), nullable=False, default="status", server_default="status")
    changed_by = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    request = db.relationship("Request", back_populates="history")
    author = db.relationship("User")


class Notification(db.Model):
    __tablename__ = "notifications"
    __table_args__ = (db.Index("ix_notifications_user_created", "user_id", "created_at"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(UUID(as_uuid=True), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    request_id = db.Column(UUID(as_uuid=True), db.ForeignKey("requests.id", ondelete="CASCADE"))
    kind = db.Column(db.String(30), nullable=False)       # request_submitted | status_changed
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    action_required = db.Column(db.Boolean, nullable=False, default=False, server_default=text("false"))
    emailed = db.Column(db.Boolean, nullable=False, default=False, server_default=text("false"))
    read_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())

    request = db.relationship("Request")

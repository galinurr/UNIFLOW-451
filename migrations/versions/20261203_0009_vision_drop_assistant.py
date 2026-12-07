"""Gemini Vision for scans and photos; remove the US7 AI assistant.

Revision ID: 0009_vision_drop_assistant
Revises: 0008_routing_notifications
Create Date: 2026-12-03

- documents.file_ext may now be jpg / png (photos and scans, read by Gemini Vision)
- documents.text_source: "file" (PDF/DOCX text layer) or "vision" (Gemini Vision)
- assistant_messages is dropped (US7 removed). faq_entries stays: US15 search uses it.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009_vision_drop_assistant"
down_revision = "0008_routing_notifications"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_documents_file_ext", "documents", type_="check")
    op.create_check_constraint("ck_documents_file_ext", "documents", "file_ext IN ('pdf', 'docx', 'jpg', 'png')")
    op.add_column("documents", sa.Column("text_source", sa.String(10)))
    op.create_check_constraint("ck_documents_text_source", "documents",
                               "text_source IS NULL OR text_source IN ('file', 'vision')")
    op.execute("UPDATE documents SET text_source = 'file' WHERE extracted_text IS NOT NULL")

    op.drop_index("ix_assistant_messages_user_created", table_name="assistant_messages")
    op.drop_table("assistant_messages")


def downgrade():
    op.create_table(
        "assistant_messages",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("status", sa.String(20)),
        sa.Column("sources", postgresql.JSONB, nullable=False),
        sa.Column("related", postgresql.JSONB, nullable=False),
        sa.Column("method", postgresql.ENUM(name="ai_method", create_type=False)),
        sa.Column("context_source", sa.String(40)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_assistant_messages_role"),
        sa.CheckConstraint("status IS NULL OR status IN ('answered', 'no_answer', 'off_topic')",
                           name="ck_assistant_messages_status"),
    )
    op.create_index("ix_assistant_messages_user_created", "assistant_messages", ["user_id", "created_at"])

    # photos cannot be represented in the old schema
    op.execute("DELETE FROM documents WHERE file_ext IN ('jpg', 'png')")
    op.drop_constraint("ck_documents_text_source", "documents", type_="check")
    op.drop_column("documents", "text_source")
    op.drop_constraint("ck_documents_file_ext", "documents", type_="check")
    op.create_check_constraint("ck_documents_file_ext", "documents", "file_ext IN ('pdf', 'docx')")

"""Deadlines: submission windows of forms, processing deadline of requests, reply deadline of
the student; the student can withdraw a request; the form check is kept for the office.

Revision ID: 0014_deadlines_and_withdrawal
Revises: 0013_form_submission_method
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0014_deadlines_and_withdrawal"
down_revision = "0013_form_submission_method"
branch_labels = None
depends_on = None

# n-th working day (Mon-Fri) after a date; public holidays are added by the app for new requests
WORKING_DAY_SQL = """(SELECT d::date FROM generate_series({start} + 1, {start} + 30, interval '1 day') AS d
                      WHERE extract(isodow FROM d) < 6 ORDER BY d OFFSET {n} - 1 LIMIT 1)"""


def upgrade():
    # a new enum value is committed before it can be used: run it outside the migration transaction
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE request_status ADD VALUE IF NOT EXISTS 'withdrawn'")

    op.add_column("university_forms", sa.Column("windows", postgresql.JSONB(), nullable=False,
                                                server_default=sa.text("'[]'::jsonb")))
    op.add_column("university_forms", sa.Column("processing_days", sa.SmallInteger(), nullable=False,
                                                server_default=sa.text("5")))
    op.create_check_constraint("ck_university_forms_processing_days", "university_forms",
                               "processing_days BETWEEN 1 AND 30")

    op.add_column("requests", sa.Column("due_date", sa.Date(), nullable=True))
    op.add_column("requests", sa.Column("reply_by", sa.Date(), nullable=True))
    op.add_column("requests", sa.Column("reminders_sent", postgresql.JSONB(), nullable=False,
                                        server_default=sa.text("'[]'::jsonb")))
    op.add_column("requests", sa.Column("check_summary", postgresql.JSONB(), nullable=True))
    op.create_index("ix_requests_due_date", "requests", ["due_date"])

    # open requests get their deadlines: 5 working days after submission (office),
    # 5 working days after the last status change (student, needs_info)
    op.execute("UPDATE requests SET due_date = " + WORKING_DAY_SQL.format(start="(submitted_at AT TIME ZONE 'Asia/Almaty')::date", n=5)
               + " WHERE status IN ('submitted', 'in_review')")
    op.execute("UPDATE requests SET reply_by = " + WORKING_DAY_SQL.format(start="(updated_at AT TIME ZONE 'Asia/Almaty')::date", n=5)
               + " WHERE status = 'needs_info'")


def downgrade():
    op.drop_index("ix_requests_due_date", table_name="requests")
    op.drop_column("requests", "check_summary")
    op.drop_column("requests", "reminders_sent")
    op.drop_column("requests", "reply_by")
    op.drop_column("requests", "due_date")
    op.drop_constraint("ck_university_forms_processing_days", "university_forms", type_="check")
    op.drop_column("university_forms", "processing_days")
    op.drop_column("university_forms", "windows")
    # PostgreSQL cannot drop one enum value: withdrawn requests become rejected, the type is rebuilt
    op.execute("UPDATE requests SET status = 'rejected' WHERE status = 'withdrawn'")
    op.execute("UPDATE request_status_changes SET new_status = 'rejected' WHERE new_status = 'withdrawn'")
    op.execute("UPDATE request_status_changes SET old_status = 'rejected' WHERE old_status = 'withdrawn'")
    op.execute("ALTER TYPE request_status RENAME TO request_status_old")
    op.execute("CREATE TYPE request_status AS ENUM ('submitted', 'in_review', 'needs_info', 'approved', 'rejected')")
    for table, column in (("requests", "status"), ("request_status_changes", "new_status"),
                          ("request_status_changes", "old_status")):
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} DROP DEFAULT")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE request_status "
                   f"USING {column}::text::request_status")
    op.execute("DROP TYPE request_status_old")

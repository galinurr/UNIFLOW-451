"""Staff and admin accounts come alive: account lifecycle (active / deactivated, password the
user must change, last login), job title, and the staff member handling a request.

Revision ID: 0015_staff_accounts
Revises: 0014_deadlines_and_withdrawal
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0015_staff_accounts"
down_revision = "0014_deadlines_and_withdrawal"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("job_title", sa.String(120), nullable=True))
    op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), nullable=False,
                                     server_default=sa.text("false")))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("requests", sa.Column("assigned_to_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("requests_assigned_to_id_fkey", "requests", "users", ["assigned_to_id"], ["id"],
                          ondelete="SET NULL")
    op.create_index("ix_requests_assigned_to_id", "requests", ["assigned_to_id"])

    # Requests already being worked on: the person who last changed the status handles them.
    op.execute("""
        UPDATE requests r SET assigned_to_id = h.changed_by
        FROM (SELECT DISTINCT ON (c.request_id) c.request_id, c.changed_by
              FROM request_status_changes c JOIN users u ON u.id = c.changed_by
              WHERE c.event = 'status' AND u.role IN ('staff', 'admin')
              ORDER BY c.request_id, c.id DESC) h
        WHERE h.request_id = r.id AND r.status IN ('in_review', 'needs_info')
    """)


def downgrade():
    op.drop_index("ix_requests_assigned_to_id", table_name="requests")
    op.drop_constraint("requests_assigned_to_id_fkey", "requests", type_="foreignkey")
    op.drop_column("requests", "assigned_to_id")
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "must_change_password")
    op.drop_column("users", "is_active")
    op.drop_column("users", "job_title")

"""Staff belong to an office; students can answer "needs information".

- users.department_id: the office of a staff member (NULL = Advising desk, sees everything)
- request_status_changes.event: "status" | "reply" | "forwarded"

Revision ID: 0011_staff_departments_replies
Revises: 0010_profile_checklist
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_staff_departments_replies"
down_revision = "0010_profile_checklist"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("department_id", sa.Integer))
    op.create_foreign_key("fk_users_department_id", "users", "departments", ["department_id"], ["id"],
                          ondelete="SET NULL")
    op.add_column("request_status_changes",
                  sa.Column("event", sa.String(20), nullable=False, server_default="status"))
    op.create_check_constraint("ck_request_status_changes_event", "request_status_changes",
                               "event IN ('status', 'reply', 'forwarded')")


def downgrade():
    op.drop_constraint("ck_request_status_changes_event", "request_status_changes", type_="check")
    op.drop_column("request_status_changes", "event")
    op.drop_constraint("fk_users_department_id", "users", type_="foreignkey")
    op.drop_column("users", "department_id")

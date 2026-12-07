"""Student profile (autofill, name check) and the document checklist.

Revision ID: 0010_profile_checklist
Revises: 0009_vision_drop_assistant
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010_profile_checklist"
down_revision = "0009_vision_drop_assistant"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("student_id", sa.String(20)))
    op.add_column("users", sa.Column("faculty", sa.String(120)))
    op.add_column("users", sa.Column("program", sa.String(120)))
    op.add_column("users", sa.Column("year_of_study", sa.SmallInteger))
    op.add_column("users", sa.Column("phone", sa.String(30)))
    op.add_column("users", sa.Column("checklist_goal", sa.String(40)))
    op.add_column("users", sa.Column("checklist_choices", postgresql.JSONB, nullable=False,
                                     server_default=sa.text("'{}'::jsonb")))
    op.create_check_constraint("ck_users_year_of_study", "users",
                               "year_of_study IS NULL OR year_of_study BETWEEN 1 AND 7")


def downgrade():
    op.drop_constraint("ck_users_year_of_study", "users", type_="check")
    for column in ("checklist_choices", "checklist_goal", "phone", "year_of_study", "program",
                   "faculty", "student_id"):
        op.drop_column("users", column)

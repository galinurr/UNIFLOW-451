"""Forms submitted outside UniFlow (university portal, external online form) and deadlines.

Revision ID: 0013_form_submission_method
Revises: 0012_offices_and_routing
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_form_submission_method"
down_revision = "0012_offices_and_routing"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("university_forms", sa.Column("submission_method", sa.String(20), nullable=False,
                                                server_default="uniflow"))
    op.add_column("university_forms", sa.Column("deadline", sa.Text(), nullable=True))
    op.create_check_constraint("ck_university_forms_submission_method", "university_forms",
                               "submission_method IN ('uniflow', 'university_portal', 'external_form')")
    op.drop_constraint("ck_university_forms_link_or_file", "university_forms", type_="check")
    op.create_check_constraint("ck_university_forms_link_or_file", "university_forms",
                               "url IS NOT NULL OR file_data IS NOT NULL OR submission_method <> 'uniflow'")


def downgrade():
    # forms without a template cannot exist in the old schema: hide them
    op.execute("UPDATE university_forms SET is_active = false WHERE url IS NULL AND file_data IS NULL")
    op.execute("UPDATE university_forms SET file_name = 'removed.docx', "
               "file_data = '\\x'::bytea WHERE url IS NULL AND file_data IS NULL")
    op.drop_constraint("ck_university_forms_link_or_file", "university_forms", type_="check")
    op.create_check_constraint("ck_university_forms_link_or_file", "university_forms",
                               "url IS NOT NULL OR file_data IS NOT NULL")
    op.drop_constraint("ck_university_forms_submission_method", "university_forms", type_="check")
    op.drop_column("university_forms", "deadline")
    op.drop_column("university_forms", "submission_method")

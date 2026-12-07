"""Interface languages, routing rules kept in sync with the seed, own brand.

- users.language: the interface language the person chose (en / ru / kk); notifications and
  emails to them are written in it.
- routing_rules.is_default: a rule the seed provides (`flask seed` keeps it up to date);
  routing_rules.customized: an administrator saved the rule in the editor, so the seed leaves it.
- The project is no longer tied to one university: the faculty "SDU Business School" is now
  "Business School" (offices, profiles and the faculty saved in requests).

Revision ID: 0016_languages_routing_sync
Revises: 0015_staff_accounts
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_languages_routing_sync"
down_revision = "0015_staff_accounts"
branch_labels = None
depends_on = None

OLD_BS, NEW_BS = "SDU Business School", "Business School"


def upgrade():
    op.add_column("users", sa.Column("language", sa.String(5), nullable=True))
    op.create_check_constraint("ck_users_language", "users", "language IS NULL OR language IN ('en', 'ru', 'kk')")

    op.add_column("routing_rules", sa.Column("is_default", sa.Boolean(), nullable=False,
                                             server_default=sa.text("false")))
    op.add_column("routing_rules", sa.Column("customized", sa.Boolean(), nullable=False,
                                             server_default=sa.text("false")))
    # The rules the seed created are named "Form: <CODE>" or "General: ..." / "Category: ...";
    # `flask seed` marks the exact set (uniflow/knowledge.py), this is only a first guess.
    op.execute("UPDATE routing_rules SET is_default = true WHERE name LIKE 'Form: %'")

    for table in ("departments", "users", "requests"):
        op.execute(sa.text(f"UPDATE {table} SET faculty = :new WHERE faculty = :old")
                   .bindparams(new=NEW_BS, old=OLD_BS))


def downgrade():
    for table in ("departments", "users", "requests"):
        op.execute(sa.text(f"UPDATE {table} SET faculty = :old WHERE faculty = :new")
                   .bindparams(new=NEW_BS, old=OLD_BS))
    op.drop_column("routing_rules", "customized")
    op.drop_column("routing_rules", "is_default")
    op.drop_constraint("ck_users_language", "users", type_="check")
    op.drop_column("users", "language")

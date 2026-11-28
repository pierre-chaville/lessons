"""glossary_entry: replace case_flag by display_mode (auto | translit)

Revision ID: 20261128_01
Revises: 20261125_01
Create Date: 2026-11-28
"""

from alembic import op
import sqlalchemy as sa


revision = "20261128_01"
down_revision = "20261125_01"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns("glossary_entry")}


def upgrade() -> None:
    # The app's startup migrations may already have applied this change.
    columns = _columns()
    if "display_mode" not in columns:
        op.add_column(
            "glossary_entry",
            sa.Column("display_mode", sa.String(), nullable=False, server_default="auto"),
        )
    if "case_flag" in columns:
        op.drop_column("glossary_entry", "case_flag")


def downgrade() -> None:
    columns = _columns()
    if "case_flag" not in columns:
        op.add_column(
            "glossary_entry",
            sa.Column("case_flag", sa.String(), nullable=False, server_default="lower"),
        )
    if "display_mode" in columns:
        op.drop_column("glossary_entry", "display_mode")

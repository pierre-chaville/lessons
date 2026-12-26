"""add the text of the synthesis sections

Revision ID: 20261226_03
Revises: 20261226_02
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa


revision = "20261226_03"
down_revision = "20261226_02"
branch_labels = None
depends_on = None

COLUMNS = ("content", "content_revision", "is_edited", "content_report")


def upgrade() -> None:
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("synthesis_section")}
    # Some columns may already have been added by the app at startup.
    for column in (
        sa.Column("content", sa.String(), nullable=False, server_default=""),
        sa.Column("content_revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_edited", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("content_report", sa.JSON(), nullable=True),
    ):
        if column.name not in existing:
            op.add_column("synthesis_section", column)


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column("synthesis_section", name)

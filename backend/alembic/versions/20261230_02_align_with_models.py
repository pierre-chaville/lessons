"""Align the existing databases with the models.

Production does not have the two parent_id indexes, and databases created from
the models have theme.description as VARCHAR. Each step does nothing where the
schema is already right.

Revision ID: 20261230_02
Revises: 20261230_01
Create Date: 2026-12-30
"""

from alembic import op
import sqlalchemy as sa

revision = "20261230_02"
down_revision = "20261230_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_course_parent_id", "course", ["parent_id"], if_not_exists=True)
    op.create_index("ix_theme_parent_id", "theme", ["parent_id"], if_not_exists=True)
    op.alter_column("theme", "description", type_=sa.Text(), existing_type=sa.String(), existing_nullable=True)


def downgrade() -> None:
    op.drop_index("ix_theme_parent_id", table_name="theme")
    op.drop_index("ix_course_parent_id", table_name="course")

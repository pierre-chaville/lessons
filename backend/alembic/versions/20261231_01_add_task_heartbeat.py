"""Add the worker and the heartbeat of the running tasks.

Revision ID: 20261231_01
Revises: 20261230_03
Create Date: 2026-12-31
"""

from alembic import op
import sqlalchemy as sa

revision = "20261231_01"
down_revision = "20261230_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("worker_id", sa.String(), nullable=True))
    op.add_column("task", sa.Column("heartbeat_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "heartbeat_at")
    op.drop_column("task", "worker_id")

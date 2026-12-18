"""add speaker (name, display order, voice sample stored as audio bytes)

Revision ID: 20261218_01
Revises: 20261129_01
Create Date: 2026-12-18
"""

from alembic import op
import sqlalchemy as sa


revision = "20261218_01"
down_revision = "20261129_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "speaker" in sa.inspect(op.get_bind()).get_table_names():
        return  # Already created by the app's startup create_all().
    op.create_table(
        "speaker",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("voice_sample", sa.LargeBinary(), nullable=True),
        sa.Column("voice_sample_format", sa.String(), nullable=True),
        sa.Column("voice_sample_duration", sa.Float(), nullable=True),
        sa.Column("voice_sample_size", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_speaker_sort_order", "speaker", ["sort_order"])


def downgrade() -> None:
    op.drop_index("ix_speaker_sort_order", table_name="speaker")
    op.drop_table("speaker")

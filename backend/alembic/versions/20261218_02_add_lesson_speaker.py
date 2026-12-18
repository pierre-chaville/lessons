"""add lesson_speaker (explicit speakers of a lesson)

Existing lessons get no rows: a lesson without speakers uses the default
speaker (the first in display order), so no backfill is needed.

Revision ID: 20261218_02
Revises: 20261218_01
Create Date: 2026-12-18
"""

from alembic import op
import sqlalchemy as sa


revision = "20261218_02"
down_revision = "20261218_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "lesson_speaker" in sa.inspect(op.get_bind()).get_table_names():
        return  # Already created by the app's startup create_all().
    op.create_table(
        "lesson_speaker",
        sa.Column(
            "lesson_id", sa.Integer(), sa.ForeignKey("lesson.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "speaker_id", sa.Integer(), sa.ForeignKey("speaker.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_index("ix_lesson_speaker_speaker_id", "lesson_speaker", ["speaker_id"])


def downgrade() -> None:
    op.drop_index("ix_lesson_speaker_speaker_id", table_name="lesson_speaker")
    op.drop_table("lesson_speaker")

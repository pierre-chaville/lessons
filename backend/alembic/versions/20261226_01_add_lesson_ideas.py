"""add lesson_idea_extraction and lesson_idea (ideas extracted from a lesson)

Revision ID: 20261226_01
Revises: 20261218_02
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa


revision = "20261226_01"
down_revision = "20261218_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "lesson_idea_extraction" in sa.inspect(op.get_bind()).get_table_names():
        return  # Already created by the app's startup create_all().
    op.create_table(
        "lesson_idea_extraction",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "lesson_id", sa.Integer(), sa.ForeignKey("lesson.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("paragraphs", sa.JSON(), nullable=False),
        sa.Column("source_hash", sa.String(), nullable=False),
        sa.Column("central_question", sa.String(), nullable=True),
        sa.Column("main_thread", sa.String(), nullable=False),
        sa.Column("parts", sa.JSON(), nullable=False),
        sa.Column("hebrew_mode", sa.String(), nullable=False),
        sa.Column("extraction_metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_lesson_idea_extraction_lesson_id", "lesson_idea_extraction", ["lesson_id"])
    op.create_index(
        "uq_lesson_idea_extraction_current",
        "lesson_idea_extraction",
        ["lesson_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "lesson_idea",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "extraction_id",
            sa.Integer(),
            sa.ForeignKey("lesson_idea_extraction.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("part_index", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("idea_type", sa.String(), nullable=True),
        sa.Column("summary", sa.String(), nullable=False),
        sa.Column("paragraph_ids", sa.JSON(), nullable=False),
        sa.Column("verbatim", sa.String(), nullable=False),
        sa.Column("verbatim_found", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_lesson_idea_extraction_id", "lesson_idea", ["extraction_id"])


def downgrade() -> None:
    op.drop_table("lesson_idea")
    op.drop_table("lesson_idea_extraction")

"""add booklet.booklet_type and the synthesis tables

Revision ID: 20261226_02
Revises: 20261226_01
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa


revision = "20261226_02"
down_revision = "20261226_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    # Both parts may already have been applied by the app at startup.
    if "booklet_type" not in {column["name"] for column in inspector.get_columns("booklet")}:
        op.add_column(
            "booklet",
            sa.Column("booklet_type", sa.String(), nullable=False, server_default="collection"),
        )
    if "booklet_synthesis" in inspector.get_table_names():
        return
    op.create_table(
        "booklet_synthesis",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "booklet_id", sa.Integer(), sa.ForeignKey("booklet.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("angle", sa.String(), nullable=True),
        sa.Column("target_words", sa.Integer(), nullable=False),
        sa.Column("extraction_ids", sa.JSON(), nullable=False),
        sa.Column("generation_metadata", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_by_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_booklet_synthesis_booklet_id", "booklet_synthesis", ["booklet_id"])
    op.create_index(
        "uq_booklet_synthesis_version", "booklet_synthesis", ["booklet_id", "version_number"], unique=True
    )
    op.create_index(
        "uq_booklet_synthesis_current",
        "booklet_synthesis",
        ["booklet_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
        sqlite_where=sa.text("is_current"),
    )
    op.create_table(
        "synthesis_chapter",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "synthesis_id",
            sa.Integer(),
            sa.ForeignKey("booklet_synthesis.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("summary", sa.String(), nullable=False),
    )
    op.create_index("ix_synthesis_chapter_synthesis_id", "synthesis_chapter", ["synthesis_id"])
    op.create_table(
        "synthesis_section",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "synthesis_id",
            sa.Integer(),
            sa.ForeignKey("booklet_synthesis.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "chapter_id",
            sa.Integer(),
            sa.ForeignKey("synthesis_chapter.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("summary", sa.String(), nullable=False),
        sa.Column("idea_ids", sa.JSON(), nullable=False),
    )
    op.create_index("ix_synthesis_section_synthesis_id", "synthesis_section", ["synthesis_id"])
    op.create_index("ix_synthesis_section_chapter_id", "synthesis_section", ["chapter_id"])


def downgrade() -> None:
    op.drop_table("synthesis_section")
    op.drop_table("synthesis_chapter")
    op.drop_table("booklet_synthesis")
    op.drop_column("booklet", "booklet_type")

"""Fill the Hebrew year of the lessons that do not have one, from their date.

The former startup migrations did this at each start. The year is now set when a
lesson is saved, so this covers only the lessons saved since the last start.

Revision ID: 20261230_03
Revises: 20261230_02
Create Date: 2026-12-30
"""

from alembic import op
from convertdate import hebrew
import sqlalchemy as sa

revision = "20261230_03"
down_revision = "20261230_02"
branch_labels = None
depends_on = None

lesson = sa.table(
    "lesson",
    sa.column("id", sa.Integer),
    sa.column("date", sa.DateTime),
    sa.column("hebrew_year", sa.String),
)


def upgrade() -> None:
    connection = op.get_bind()
    rows = connection.execute(
        sa.select(lesson.c.id, lesson.c.date).where(sa.func.trim(sa.func.coalesce(lesson.c.hebrew_year, "")) == "")
    ).all()
    for lesson_id, date in rows:
        if date is not None:
            year, _month, _day = hebrew.from_gregorian(date.year, date.month, date.day)
            connection.execute(sa.update(lesson).where(lesson.c.id == lesson_id).values(hebrew_year=str(year)))


def downgrade() -> None:
    """Nothing to undo: the years are correct for the former version too."""

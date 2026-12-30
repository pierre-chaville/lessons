"""Database access for the sources of lessons."""

from typing import List

from sqlmodel import Session, select

from app.models import LessonSource


def get_lesson_sources(session: Session, lesson_id: int) -> List[LessonSource]:
    """Get all sources for a lesson, ordered by paragraph_index then id."""
    statement = (
        select(LessonSource)
        .where(LessonSource.lesson_id == lesson_id)
        .order_by(LessonSource.paragraph_index, LessonSource.id)
    )
    return list(session.exec(statement).all())


def create_lesson_source(session: Session, **kwargs) -> LessonSource:
    """Create a single lesson source row."""
    source = LessonSource(**kwargs)
    session.add(source)
    return source


def delete_lesson_sources(session: Session, lesson_id: int) -> int:
    """Delete all sources for a lesson. Returns count deleted."""
    sources = get_lesson_sources(session, lesson_id)
    count = len(sources)
    for s in sources:
        session.delete(s)
    return count

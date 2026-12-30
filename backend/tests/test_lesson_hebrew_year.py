"""The Hebrew year of a lesson is computed from its date when it is saved without one."""

from datetime import datetime

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import Lesson
from app.schemas.lesson import LessonCreate, LessonUpdate
from app.services import lessons as lesson_service


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def lesson(session: Session) -> Lesson:
    lesson = Lesson(title="Lesson", filename="a.mp3", date=datetime(2026, 1, 1), hebrew_year="5700")
    session.add(lesson)
    session.commit()
    return lesson


def test_a_lesson_created_without_date_has_a_year(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lesson_service, "s3_enabled", lambda: True)
    monkeypatch.setattr(lesson_service, "rename_audio_object", lambda *_args: None)
    created = lesson_service.create_lesson_with_audio(LessonCreate(title="New", filename="temp.mp3"), session)
    assert session.get(Lesson, created.id).hebrew_year


def test_clearing_the_year_in_an_update_computes_it(session: Session, lesson: Lesson) -> None:
    lesson_service.update_lesson_data(lesson.id, LessonUpdate(hebrew_year=""), session, assigned_by="user_1")
    session.refresh(lesson)
    assert lesson.hebrew_year == "5786"


def test_an_update_of_another_field_keeps_the_year(session: Session, lesson: Lesson) -> None:
    lesson_service.update_lesson_data(lesson.id, LessonUpdate(title="New"), session, assigned_by="user_1")
    session.refresh(lesson)
    assert lesson.hebrew_year == "5700"


def test_clearing_the_year_in_a_csv_computes_it(session: Session, lesson: Lesson) -> None:
    csv = f"id,hebrew_date\n{lesson.id},\n".encode()
    lesson_service.import_lessons_csv(session=session, csv_bytes=csv, assigned_by="user_1")
    session.refresh(lesson)
    assert lesson.hebrew_year == "5786"

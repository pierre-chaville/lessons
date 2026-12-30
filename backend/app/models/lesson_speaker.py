"""SQLModel table model for the speakers of a lesson (many-to-many)."""

from sqlalchemy import Column, ForeignKey, Integer
from sqlmodel import Field, SQLModel


class LessonSpeaker(SQLModel, table=True):
    """A speaker explicitly assigned to a lesson.

    A lesson without any row here uses the default speaker (the first one in
    the speakers' display order): see services.transcription.lesson_speakers.
    """

    __tablename__ = "lesson_speaker"
    __table_args__ = {"extend_existing": True}

    lesson_id: int = Field(
        sa_column=Column(Integer, ForeignKey("lesson.id", ondelete="CASCADE"), primary_key=True)
    )
    speaker_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("speaker.id", ondelete="CASCADE"), primary_key=True, index=True
        )
    )

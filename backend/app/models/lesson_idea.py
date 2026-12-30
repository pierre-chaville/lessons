"""SQLModel table models for the ideas extracted from a lesson."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import NaiveDatetime
from sqlalchemy import JSON, Boolean, Column, ForeignKey, Index, Integer, String, text
from sqlmodel import Field, SQLModel

from app.schemas.common import DEFAULT_HEBREW_MODE


class LessonIdeaExtraction(SQLModel, table=True):
    """One extraction of the ideas of a lesson.

    ``paragraphs`` is a frozen, numbered copy of the edited text: paragraph ids
    are positions, so they would shift when the edited text changes. Ideas (and
    later the citations of a synthesis) always refer to this copy.
    """

    __tablename__ = "lesson_idea_extraction"
    __table_args__ = (
        Index(
            "uq_lesson_idea_extraction_current",
            "lesson_id",
            unique=True,
            postgresql_where=text("is_current"),
            sqlite_where=text("is_current"),
        ),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    lesson_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("lesson.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    is_current: bool = Field(default=True, sa_column=Column(Boolean, nullable=False))
    # [{"id": "P001", "index": 0, "text": "...", "is_heading": false}]
    paragraphs: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    source_hash: str
    central_question: Optional[str] = None
    main_thread: str
    # [{"part_index": 1, "title": "..."}]
    parts: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    hebrew_mode: str = Field(
        default=DEFAULT_HEBREW_MODE.value, sa_column=Column(String, nullable=False)
    )
    # Prompt, model, idea types and validation report of the extraction.
    extraction_metadata: Dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: NaiveDatetime = Field(default_factory=datetime.utcnow)


class LessonIdea(SQLModel, table=True):
    """One idea of an extraction, with the paragraphs that support it."""

    __tablename__ = "lesson_idea"
    __table_args__ = {"extend_existing": True}

    id: Optional[int] = Field(default=None, primary_key=True)
    extraction_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("lesson_idea_extraction.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    position: int  # 1-based order of appearance in the lesson
    part_index: int
    title: str
    idea_type: Optional[str] = None  # None: the LLM returned a type that is not configured
    summary: str
    paragraph_ids: List[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    verbatim: str
    verbatim_found: bool = Field(sa_column=Column(Boolean, nullable=False))

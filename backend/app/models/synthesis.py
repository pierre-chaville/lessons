"""SQLModel table models for the multi-document synthesis of a booklet."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import NaiveDatetime
from sqlalchemy import JSON, Boolean, Column, ForeignKey, Index, Integer, String, false, text
from sqlmodel import Field, SQLModel


class BookletSynthesis(SQLModel, table=True):
    """One version of the synthesis of a booklet.

    A version without chapters only has groups of ideas (its plan is not made yet).
    """

    __tablename__ = "booklet_synthesis"
    __table_args__ = (
        Index("uq_booklet_synthesis_version", "booklet_id", "version_number", unique=True),
        Index(
            "uq_booklet_synthesis_current",
            "booklet_id",
            unique=True,
            postgresql_where=text("is_current"),
            sqlite_where=text("is_current"),
        ),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    booklet_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("booklet.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    version_number: int
    is_current: bool = Field(default=True, sa_column=Column(Boolean, nullable=False))
    title: Optional[str] = None
    # Orientation given by the user at launch.
    angle: Optional[str] = None
    target_words: int
    # LessonIdeaExtraction ids: the ideas this version was made from.
    extraction_ids: List[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # {"group": {...}, "plan": {...}}: prompt, model, options and validation report of each step.
    generation_metadata: Dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    # Incremented on every change, so that two users cannot overwrite each other's edits.
    revision: int = Field(default=1)
    created_by_id: Optional[str] = None
    created_at: NaiveDatetime = Field(default_factory=datetime.utcnow)
    updated_at: NaiveDatetime = Field(default_factory=datetime.utcnow)


class SynthesisChapter(SQLModel, table=True):
    """A chapter of the plan."""

    __tablename__ = "synthesis_chapter"
    __table_args__ = {"extend_existing": True}

    id: Optional[int] = Field(default=None, primary_key=True)
    synthesis_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("booklet_synthesis.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    position: int
    title: str
    summary: str = ""


class SynthesisSection(SQLModel, table=True):
    """A section of the synthesis: one group of ideas."""

    __tablename__ = "synthesis_section"
    __table_args__ = {"extend_existing": True}

    id: Optional[int] = Field(default=None, primary_key=True)
    synthesis_id: int = Field(
        sa_column=Column(
            Integer, ForeignKey("booklet_synthesis.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    # Empty before the plan is made, or when the section is not in the plan.
    chapter_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer, ForeignKey("synthesis_chapter.id", ondelete="SET NULL"), nullable=True, index=True
        ),
    )
    # Position in the chapter, or among the sections without chapter.
    position: int
    title: str
    summary: str = ""
    # LessonIdea ids.
    idea_ids: List[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # Markdown with citations such as [E12:P003] (see services/synthesis/citations.py).
    # Empty until the section is written.
    content: str = Field(default="", sa_column=Column(String, nullable=False, server_default=""))
    # Incremented on every change of the text, so that edits are never overwritten.
    content_revision: int = Field(default=0, sa_column=Column(Integer, nullable=False, server_default="0"))
    # The text was edited by hand since it was written by the LLM.
    is_edited: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default=false()))
    # {"unknown_references": references removed, "uncited_paragraphs": paragraphs without citation}
    content_report: Optional[Dict[str, int]] = Field(default=None, sa_column=Column(JSON, nullable=True))

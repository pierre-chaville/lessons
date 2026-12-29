"""Schemas for lesson ideas: LLM structured output and API response."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import HebrewMode


# LLM output. The field names are the ones used in the extraction prompt.
class ExtractedPart(BaseModel):
    part_index: int = Field(description="1-based index of the part")
    title: str = Field(description="Title of this lesson part or chapter")


class ExtractedIdea(BaseModel):
    title: str = Field(description="Short idea title")
    idea_type: str = Field(description="Idea type from the provided list")
    part_index: int = Field(description="Index of the part where this idea belongs")
    summary: str = Field(description="Concise explanation of the idea")
    paragraph_ids: list[str] = Field(
        description="List of paragraph IDs that support this idea, e.g. P001, P002"
    )
    representative_verbatim: str = Field(
        description="A short direct quote from the lesson that represents this idea"
    )


class LessonExtraction(BaseModel):
    question_centrale: str | None = Field(
        description="Central question of the lesson, explicit or implicit; null if there is none"
    )
    fil_conducteur: str = Field(description="Main thread of the lesson in 4 to 6 sentences")
    parts: list[ExtractedPart] = Field(
        description="3 to 6 sections of the lesson, in the order in which they are presented"
    )
    ideas: list[ExtractedIdea] = Field(description="Ideas extracted from the lesson")


# API response.
class LessonIdeaPart(BaseModel):
    part_index: int
    title: str


class LessonIdeaParagraph(BaseModel):
    """A paragraph of the edited text as it was at extraction time."""

    id: str
    index: int
    text: str
    is_heading: bool


class LessonIdeaResponse(BaseModel):
    id: int
    position: int
    part_index: int
    title: str
    idea_type: str | None
    summary: str
    paragraph_ids: list[str]
    verbatim: str
    verbatim_found: bool


class LessonIdeasResponse(BaseModel):
    """Current ideas of a lesson."""

    id: int
    created_at: datetime
    # The edited text has changed since the extraction.
    is_outdated: bool
    # Mode of the generated texts: the prompt may ask for the Hebrew alphabet even
    # when the edited text is transliterated.
    hebrew_mode: HebrewMode
    # Mode of the edited text the paragraphs were copied from.
    paragraphs_hebrew_mode: HebrewMode
    central_question: str | None
    main_thread: str
    parts: list[LessonIdeaPart]
    ideas: list[LessonIdeaResponse]
    paragraphs: list[LessonIdeaParagraph]

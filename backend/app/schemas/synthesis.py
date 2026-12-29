"""Schemas for the synthesis of a booklet: LLM structured output, requests and responses."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.schemas.glossary import LessonHebrewTerm

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]


# LLM output.
class IdeaGroup(BaseModel):
    title: str = Field(description="Title of the group of ideas")
    summary: str = Field(description="Summary of the common theme of the group")
    idea_ids: list[int] = Field(description="Numeric identifiers of the ideas belonging to this group")


class GroupedIdeasResult(BaseModel):
    groups: list[IdeaGroup] = Field(description="List of idea groups")


class PlanChapter(BaseModel):
    title: str = Field(description="Title of the chapter")
    summary: str = Field(description="Summary of the chapter")
    group_indices: list[int] = Field(description="Indexes of the groups of this chapter, in reading order")


class PlanResult(BaseModel):
    title: str = Field(description="Global title of the synthesis")
    chapters: list[PlanChapter] = Field(description="Chapters of the plan, in reading order")


class Assignment(BaseModel):
    item_id: int = Field(description="Identifier of the item to place")
    target_id: int = Field(description="Identifier of the destination")


class AssignmentResult(BaseModel):
    assignments: list[Assignment] = Field(description="One entry per item to place")



class SectionText(BaseModel):
    text: str = Field(description="Text of the section, with the references of the cited paragraphs in brackets")


# Requests.
class SynthesisGroupRequest(BaseModel):
    angle: LongText | None = None
    target_words: int | None = Field(default=None, ge=500, le=200_000)
    # Computed from the target length and the number of ideas when omitted.
    min_groups: int | None = Field(default=None, ge=1, le=500)
    max_groups: int | None = Field(default=None, ge=1, le=500)
    use_flex: bool = False

    @model_validator(mode="after")
    def check_range(self) -> "SynthesisGroupRequest":
        if (self.min_groups is None) != (self.max_groups is None):
            raise ValueError("Give both min_groups and max_groups, or neither")
        if self.min_groups is not None and self.max_groups is not None and self.min_groups > self.max_groups:
            raise ValueError("min_groups must not exceed max_groups")
        return self


class SynthesisPlanRequest(BaseModel):
    # Computed from the number of groups when omitted.
    min_chapters: int | None = Field(default=None, ge=1, le=100)
    max_chapters: int | None = Field(default=None, ge=1, le=100)
    use_flex: bool = False

    @model_validator(mode="after")
    def check_range(self) -> "SynthesisPlanRequest":
        if (self.min_chapters is None) != (self.max_chapters is None):
            raise ValueError("Give both min_chapters and max_chapters, or neither")
        if (
            self.min_chapters is not None
            and self.max_chapters is not None
            and self.min_chapters > self.max_chapters
        ):
            raise ValueError("min_chapters must not exceed max_chapters")
        return self


class SynthesisSectionUpdate(BaseModel):
    id: int
    title: Title
    summary: LongText = ""


class SynthesisChapterUpdate(BaseModel):
    # None for a new chapter.
    id: int | None = None
    title: Title
    summary: LongText = ""
    sections: list[SynthesisSectionUpdate] = Field(default_factory=list)


class SynthesisPlanUpdate(BaseModel):
    """The whole plan: every section of the version must appear exactly once."""

    revision: int
    title: LongText | None = None
    chapters: list[SynthesisChapterUpdate] = Field(default_factory=list)
    unplanned_sections: list[SynthesisSectionUpdate] = Field(default_factory=list)



class SynthesisWriteRequest(BaseModel):
    """Write the sections of the plan that have no text, unless another scope is given."""

    # Only this section, even if it already has a text.
    section_id: int | None = None
    # All the sections, in a new version with the same plan.
    rewrite_all: bool = False
    use_flex: bool = False

    @model_validator(mode="after")
    def check_scope(self) -> "SynthesisWriteRequest":
        if self.rewrite_all and self.section_id is not None:
            raise ValueError("Give either section_id or rewrite_all")
        return self


class SynthesisSectionTextUpdate(BaseModel):
    content_revision: int
    content: str = Field(max_length=100_000)


# Responses.
IdeasState = Literal["ready", "outdated", "missing", "in_progress"]


class SynthesisLessonStatus(BaseModel):
    lesson_id: int
    hashid: str
    title: str
    is_validated: bool
    has_edited_text: bool
    ideas_state: IdeasState
    ideas_count: int


class SynthesisTaskStatus(BaseModel):
    id: int
    task_type: str
    status: str
    error: str | None
    created_at: datetime


class SynthesisVersionSummary(BaseModel):
    id: int
    version_number: int
    is_current: bool
    title: str | None
    angle: str | None
    target_words: int
    chapters_count: int
    sections_count: int
    # Sections of the plan that have a text.
    written_sections_count: int
    # The lessons of the booklet, or their ideas, have changed since the grouping.
    is_outdated: bool
    created_at: datetime


class BookletSynthesisOverview(BaseModel):
    """Everything about the synthesis of a booklet except the content of its versions."""

    lessons: list[SynthesisLessonStatus]
    default_target_words: int
    versions: list[SynthesisVersionSummary]
    # Latest synthesis task.
    task: SynthesisTaskStatus | None


class SynthesisIdeaResponse(BaseModel):
    id: int
    lesson_id: int
    title: str
    idea_type: str | None
    summary: str


class SynthesisSectionResponse(BaseModel):
    id: int
    title: str
    summary: str
    idea_ids: list[int]
    # Markdown with citations such as [E12:P003]; empty when not written.
    content: str
    content_revision: int
    is_edited: bool
    content_report: dict[str, int] | None


class SynthesisChapterResponse(BaseModel):
    id: int
    title: str
    summary: str
    sections: list[SynthesisSectionResponse]


class SynthesisLessonReference(BaseModel):
    id: int
    hashid: str
    title: str


class SynthesisParagraph(BaseModel):
    """A lesson paragraph that a section can cite."""

    reference: str
    lesson_id: int
    text: str


class SynthesisCitation(BaseModel):
    """A paragraph cited in the text. Lesson and text are empty if the lesson was deleted."""

    reference: str
    number: int
    lesson_id: int | None
    text: str | None


class SynthesisVersionResponse(BaseModel):
    """Content of one version."""

    id: int
    version_number: int
    is_current: bool
    revision: int
    title: str | None
    angle: str | None
    target_words: int
    chapters: list[SynthesisChapterResponse]
    unplanned_sections: list[SynthesisSectionResponse]
    # Every idea used by this version, and the lessons they come from.
    ideas: list[SynthesisIdeaResponse]
    unassigned_idea_ids: list[int]
    lessons: list[SynthesisLessonReference]
    # Numbered in the order of the plan.
    citations: list[SynthesisCitation]
    # Glossary entries found in the texts above, to display them in the user's Hebrew mode.
    hebrew_terms: list[LessonHebrewTerm]


class PublishedSynthesisSummary(BaseModel):
    """A finished synthesis, in the list shown to readers."""

    booklet_id: int
    title: str
    updated_at: datetime


class PublishedSynthesisList(BaseModel):
    items: list[PublishedSynthesisSummary]
    # Glossary entries found in the titles.
    hebrew_terms: list[LessonHebrewTerm]


class PublishedSection(BaseModel):
    id: int
    title: str
    content: str


class PublishedChapter(BaseModel):
    id: int
    title: str
    sections: list[PublishedSection]


class PublishedSynthesis(PublishedSynthesisSummary):
    """What a reader can see: the text and the lesson paragraphs it cites."""

    chapters: list[PublishedChapter]
    citations: list[SynthesisCitation]
    lessons: list[SynthesisLessonReference]
    hebrew_terms: list[LessonHebrewTerm]

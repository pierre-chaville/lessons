"""Pydantic request/response schemas (non-table models)."""

from app.schemas.common import Metadata, TranscriptMetadata
from app.schemas.source import Source, LessonSourceResponse
from app.schemas.lesson import (
    Segment,
    EditedParagraph,
    EditedAlignment,
    EditedTranscript,
    LessonCreate,
    LessonUpdate,
    LessonListResponse,
    LessonResponse,
)
from app.schemas.course import CourseCreate, CourseUpdate
from app.schemas.theme import ThemeCreate, ThemeUpdate
from app.schemas.task import TaskCreate, TaskResponse
from app.schemas.search import SearchMatchSegment, SearchLessonResult
from app.schemas.config import ConfigUpdate
from app.schemas.sefaria_cache import SefariaCacheCreate, SefariaCacheUpdate, SefariaCacheResponse
from app.schemas.model_preset import ModelPresetCreate, ModelPresetUpdate, ModelPresetResponse

__all__ = [
    "Metadata",
    "TranscriptMetadata",
    "Source",
    "LessonSourceResponse",
    "Segment",
    "EditedParagraph",
    "EditedAlignment",
    "EditedTranscript",
    "LessonCreate",
    "LessonUpdate",
    "LessonListResponse",
    "LessonResponse",
    "CourseCreate",
    "CourseUpdate",
    "ThemeCreate",
    "ThemeUpdate",
    "TaskCreate",
    "TaskResponse",
    "SearchMatchSegment",
    "SearchLessonResult",
    "ConfigUpdate",
    "SefariaCacheCreate",
    "SefariaCacheUpdate",
    "SefariaCacheResponse",
    "ModelPresetCreate",
    "ModelPresetUpdate",
    "ModelPresetResponse",
]

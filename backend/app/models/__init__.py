"""SQLModel table models."""

from app.models.app_config import AppConfig
from app.models.course import Course
from app.models.theme import Theme
from app.models.speaker import Speaker
from app.models.lesson_speaker import LessonSpeaker
from app.models.lesson import Lesson
from app.models.lesson_editor import LessonEditor
from app.models.lesson_source import LessonSource
from app.models.lesson_idea import LessonIdea, LessonIdeaExtraction
from app.models.task import TASK_ORIGIN_BOOKLET, TASK_ORIGIN_LESSON, Task
from app.models.model_preset import ModelPreset
from app.models.glossary import GlossaryEntry, LegacyGlossaryEntry
from app.models.sefaria_cache import SefariaCache
from app.models.versioning import ContentVersion, ContentType, VersionSource
from app.models.preference_versioning import PreferenceVersion, PreferenceVersionSource
from app.models.audit import AuditLog
from app.models.user_preference import UserPreference
from app.models.booklet import (
    Booklet,
    BookletItem,
    BookletItemType,
    BookletGeneration,
    BookletStatus,
    BookletType,
    GenerationFormat,
    GenerationStatus,
)
from app.models.synthesis import BookletSynthesis, SynthesisChapter, SynthesisSection

__all__ = [
    "AppConfig",
    "Course",
    "Theme",
    "Speaker",
    "LessonSpeaker",
    "Lesson",
    "LessonEditor",
    "LessonSource",
    "LessonIdea",
    "LessonIdeaExtraction",
    "Task",
    "TASK_ORIGIN_LESSON",
    "TASK_ORIGIN_BOOKLET",
    "ModelPreset",
    "GlossaryEntry",
    "LegacyGlossaryEntry",
    "SefariaCache",
    "ContentVersion",
    "ContentType",
    "VersionSource",
    "PreferenceVersion",
    "PreferenceVersionSource",
    "AuditLog",
    "UserPreference",
    "Booklet",
    "BookletItem",
    "BookletItemType",
    "BookletGeneration",
    "BookletStatus",
    "BookletType",
    "BookletSynthesis",
    "SynthesisChapter",
    "SynthesisSection",
    "GenerationFormat",
    "GenerationStatus",
]

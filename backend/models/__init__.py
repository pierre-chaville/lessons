"""SQLModel table models."""

from models.app_config import AppConfig
from models.course import Course
from models.theme import Theme
from models.speaker import Speaker
from models.lesson_speaker import LessonSpeaker
from models.lesson import Lesson
from models.lesson_editor import LessonEditor
from models.lesson_source import LessonSource
from models.lesson_idea import LessonIdea, LessonIdeaExtraction
from models.task import TASK_ORIGIN_BOOKLET, TASK_ORIGIN_LESSON, Task
from models.model_preset import ModelPreset
from models.glossary import GlossaryEntry, LegacyGlossaryEntry
from models.sefaria_cache import SefariaCache
from models.versioning import ContentVersion, ContentType, VersionSource
from models.preference_versioning import PreferenceVersion, PreferenceVersionSource
from models.audit import AuditLog
from models.user_preference import UserPreference
from models.booklet import (
    Booklet,
    BookletItem,
    BookletItemType,
    BookletGeneration,
    BookletStatus,
    BookletType,
    GenerationFormat,
    GenerationStatus,
)
from models.synthesis import BookletSynthesis, SynthesisChapter, SynthesisSection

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

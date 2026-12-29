"""CRUD operations for database models"""

from enum import Enum
from sqlalchemy import String, cast, delete, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import load_only, selectinload
from sqlmodel import Session, select, func
from typing import Any, Dict, List, Optional
from datetime import datetime

from app.utils.hebrew_text import hebrew_consonants, normalize_hebrew
from app.models import (
    Lesson,
    LessonEditor,
    LessonSource,
    Course,
    Theme,
    Task,
    SefariaCache,
    ContentVersion,
    ModelPreset,
    GlossaryEntry,
    LegacyGlossaryEntry,
    UserPreference,
)


# Course CRUD
def create_course(
    session: Session,
    name: str,
    description: Optional[str] = None,
    parent_id: Optional[int] = None,
    sort_order: Optional[int] = None,
) -> Course:
    """Create a new course. Auto-assigns sort_order at end of siblings if not provided."""
    if sort_order is None:
        max_order = session.exec(
            select(func.coalesce(func.max(Course.sort_order), -1))
            .where(Course.parent_id == parent_id)
        ).one()
        sort_order = max_order + 1
    course = Course(name=name, description=description, parent_id=parent_id, sort_order=sort_order)
    session.add(course)
    session.commit()
    session.refresh(course)
    return course


def get_course(session: Session, course_id: int) -> Optional[Course]:
    """Get course by ID"""
    return session.get(Course, course_id)


def get_all_courses(session: Session) -> List[Course]:
    """Get all courses ordered by sort_order, then name"""
    statement = select(Course).order_by(Course.sort_order, Course.name)
    return list(session.exec(statement).all())


def update_course(
    session: Session,
    course_id: int,
    name: Optional[str] = None,
    description: Optional[str] = None,
    parent_id: object = None,
    sort_order: Optional[int] = None,
) -> Optional[Course]:
    """Update a course. Pass parent_id=0 to clear the parent."""
    course = session.get(Course, course_id)
    if course:
        if name is not None:
            course.name = name
        if description is not None:
            course.description = description
        if parent_id is not None:
            course.parent_id = parent_id if parent_id != 0 else None
        if sort_order is not None:
            course.sort_order = sort_order
        session.add(course)
        session.commit()
        session.refresh(course)
    return course


def delete_course(session: Session, course_id: int) -> bool:
    """Delete a course (re-parents children to this course's parent)."""
    course = session.get(Course, course_id)
    if course:
        children = list(
            session.exec(select(Course).where(Course.parent_id == course_id)).all()
        )
        for child in children:
            child.parent_id = course.parent_id
            session.add(child)
        session.delete(course)
        session.commit()
        return True
    return False


# Theme CRUD
def create_theme(
    session: Session,
    name: str,
    description: Optional[str] = None,
    parent_id: Optional[int] = None,
    sort_order: Optional[int] = None,
) -> Theme:
    """Create a new theme. Auto-assigns sort_order at end of siblings if not provided."""
    if sort_order is None:
        max_order = session.exec(
            select(func.coalesce(func.max(Theme.sort_order), -1))
            .where(Theme.parent_id == parent_id)
        ).one()
        sort_order = max_order + 1
    theme = Theme(
        name=name,
        description=description,
        parent_id=parent_id,
        sort_order=sort_order,
    )
    session.add(theme)
    session.commit()
    session.refresh(theme)
    return theme


def get_theme(session: Session, theme_id: int) -> Optional[Theme]:
    """Get theme by ID"""
    return session.get(Theme, theme_id)


def get_all_themes(session: Session) -> List[Theme]:
    """Get all themes ordered by sort_order, then name"""
    statement = select(Theme).order_by(Theme.sort_order, Theme.name)
    return list(session.exec(statement).all())


def get_themes_by_ids(session: Session, theme_ids: List[int]) -> List[Theme]:
    """Get themes by list of IDs"""
    if not theme_ids:
        return []
    statement = select(Theme).where(Theme.id.in_(theme_ids))
    return list(session.exec(statement).all())


def update_theme(
    session: Session,
    theme_id: int,
    name: Optional[str] = None,
    description: Optional[str] = None,
    parent_id: object = None,
    sort_order: Optional[int] = None,
    *,
    update_description: bool = False,
) -> Optional[Theme]:
    """Update a theme. Pass parent_id=0 to clear the parent.

    Description is applied when a value is provided, or when update_description
    is set so an explicit null can clear it.
    """
    theme = session.get(Theme, theme_id)
    if theme:
        if name is not None:
            theme.name = name
        if description is not None or update_description:
            theme.description = description
        if parent_id is not None:
            theme.parent_id = parent_id if parent_id != 0 else None
        if sort_order is not None:
            theme.sort_order = sort_order
        session.add(theme)
        session.commit()
        session.refresh(theme)
    return theme


def delete_theme(session: Session, theme_id: int) -> bool:
    """Delete a theme.

    Children are re-parented to this theme's parent, and the theme id is
    removed from lessons that referenced it.
    """
    theme = session.get(Theme, theme_id)
    if theme:
        children = list(
            session.exec(select(Theme).where(Theme.parent_id == theme_id)).all()
        )
        for child in children:
            child.parent_id = theme.parent_id
            session.add(child)

        lessons = list(
            session.exec(
                select(Lesson).where(Lesson.themes_json.is_not(None))
            ).all()
        )
        for lesson in lessons:
            theme_ids = lesson.get_themes()
            if theme_id in theme_ids:
                lesson.set_themes([item for item in theme_ids if item != theme_id])
                session.add(lesson)

        session.delete(theme)
        session.commit()
        return True
    return False


# ModelPreset CRUD
def create_model_preset(
    session: Session,
    name: str,
    provider: str,
    model_id: str,
    temperature: float = 0.7,
    cost_input_per_m_tokens: float = 0.0,
    cost_output_per_m_tokens: float = 0.0,
    flex_cost_ratio: float = 0.5,
    thinking_mode: Optional[dict] = None,
    supports_audio_input: bool = False,
) -> ModelPreset:
    """Create a new model preset."""
    preset = ModelPreset(
        name=name,
        provider=provider,
        model_id=model_id,
        temperature=temperature,
        cost_input_per_m_tokens=cost_input_per_m_tokens,
        cost_output_per_m_tokens=cost_output_per_m_tokens,
        flex_cost_ratio=flex_cost_ratio,
        thinking_mode=thinking_mode or {},
        supports_audio_input=supports_audio_input,
    )
    session.add(preset)
    session.commit()
    session.refresh(preset)
    return preset


def get_model_preset(session: Session, preset_id: int) -> Optional[ModelPreset]:
    """Get a model preset by ID."""
    return session.get(ModelPreset, preset_id)


def get_all_model_presets(session: Session) -> List[ModelPreset]:
    """Get all model presets."""
    statement = select(ModelPreset).order_by(ModelPreset.name)
    return list(session.exec(statement).all())


def update_model_preset(
    session: Session,
    preset_id: int,
    name: Optional[str] = None,
    provider: Optional[str] = None,
    model_id: Optional[str] = None,
    temperature: Optional[float] = None,
    cost_input_per_m_tokens: Optional[float] = None,
    cost_output_per_m_tokens: Optional[float] = None,
    flex_cost_ratio: Optional[float] = None,
    thinking_mode: Optional[dict] = None,
    supports_audio_input: Optional[bool] = None,
) -> Optional[ModelPreset]:
    """Update an existing model preset."""
    preset = session.get(ModelPreset, preset_id)
    if not preset:
        return None

    if name is not None:
        preset.name = name
    if provider is not None:
        preset.provider = provider
    if model_id is not None:
        preset.model_id = model_id
    if temperature is not None:
        preset.temperature = temperature
    if cost_input_per_m_tokens is not None:
        preset.cost_input_per_m_tokens = cost_input_per_m_tokens
    if cost_output_per_m_tokens is not None:
        preset.cost_output_per_m_tokens = cost_output_per_m_tokens
    if flex_cost_ratio is not None:
        preset.flex_cost_ratio = flex_cost_ratio
    if thinking_mode is not None:
        preset.thinking_mode = thinking_mode
    if supports_audio_input is not None:
        preset.supports_audio_input = supports_audio_input
    preset.updated_at = datetime.utcnow()

    session.add(preset)
    session.commit()
    session.refresh(preset)
    return preset


def delete_model_preset(session: Session, preset_id: int) -> bool:
    """Delete a model preset."""
    preset = session.get(ModelPreset, preset_id)
    if not preset:
        return False
    session.delete(preset)
    session.commit()
    return True


# Glossary CRUD
class GlossaryConflictError(Exception):
    """Another glossary entry already has the same hebrew_norm key."""


# Fields a caller may set on a GlossaryEntry (hebrew_norm/hebrew_cons are derived).
GLOSSARY_EDITABLE_FIELDS = (
    "hebrew",
    "translit",
    "aliases",
    "type",
    "display_mode",
    "status",
    "source",
    "context_lesson",
    "context_paragraph",
    "translation",
    "sefaria_title",
    "sefaria_ref",
)


def _apply_glossary_fields(entry: GlossaryEntry, fields: Dict[str, Any]) -> None:
    for name, value in fields.items():
        if name not in GLOSSARY_EDITABLE_FIELDS:
            raise ValueError(f"Unknown glossary field: {name}")
        if isinstance(value, Enum):
            value = value.value
        setattr(entry, name, value)
    entry.hebrew_norm = normalize_hebrew(entry.hebrew)
    entry.hebrew_cons = hebrew_consonants(entry.hebrew)


def _ensure_unique_hebrew_norm(
    session: Session, hebrew_norm: str, exclude_id: Optional[int] = None
) -> None:
    existing = get_glossary_entry_by_hebrew_norm(session, hebrew_norm)
    if existing and existing.id != exclude_id:
        raise GlossaryConflictError(hebrew_norm)


def create_glossary_entry(session: Session, fields: Dict[str, Any]) -> GlossaryEntry:
    """Create a glossary entry; raises GlossaryConflictError on duplicate key."""
    entry = GlossaryEntry(hebrew="", hebrew_norm="", hebrew_cons="")
    _apply_glossary_fields(entry, fields)
    _ensure_unique_hebrew_norm(session, entry.hebrew_norm)
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def get_glossary_entry(session: Session, entry_id: int) -> Optional[GlossaryEntry]:
    """Get glossary entry by ID."""
    return session.get(GlossaryEntry, entry_id)


def get_glossary_entry_by_hebrew_norm(session: Session, hebrew_norm: str) -> Optional[GlossaryEntry]:
    """Get glossary entry by its exact key."""
    statement = select(GlossaryEntry).where(GlossaryEntry.hebrew_norm == hebrew_norm)
    return session.exec(statement).first()


def get_all_glossary_entries(session: Session) -> List[GlossaryEntry]:
    """Get all glossary entries, ordered by consonantal form."""
    statement = select(GlossaryEntry).order_by(GlossaryEntry.hebrew_cons, GlossaryEntry.id)
    return list(session.exec(statement).all())


def list_glossary_entries(
    session: Session,
    query: Optional[str] = None,
    entry_type: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1,
    per_page: int = 50,
) -> tuple[List[GlossaryEntry], int]:
    """Filtered, paginated glossary listing. Returns (entries, total).

    ``query`` matches Hebrew (ignoring niqqud) or, case-insensitively,
    the transliteration, aliases or translation.
    """
    conditions = []
    if query and query.strip():
        text_query = query.strip()
        like = f"%{text_query}%"
        matches = [
            GlossaryEntry.translit.ilike(like),
            cast(GlossaryEntry.aliases, String).ilike(like),
            GlossaryEntry.translation.ilike(like),
        ]
        cons_query = hebrew_consonants(text_query)
        if cons_query:
            matches.append(GlossaryEntry.hebrew_cons.contains(cons_query))
        conditions.append(or_(*matches))
    if entry_type:
        conditions.append(GlossaryEntry.type == entry_type)
    if status:
        conditions.append(GlossaryEntry.status == status)

    total = session.exec(select(func.count()).select_from(GlossaryEntry).where(*conditions)).one()
    statement = (
        select(GlossaryEntry)
        .where(*conditions)
        .order_by(GlossaryEntry.hebrew_cons, GlossaryEntry.id)
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    return list(session.exec(statement).all()), int(total)


def update_glossary_entry(
    session: Session, entry_id: int, fields: Dict[str, Any]
) -> Optional[GlossaryEntry]:
    """Update a glossary entry; raises GlossaryConflictError on duplicate key."""
    entry = session.get(GlossaryEntry, entry_id)
    if not entry:
        return None
    _apply_glossary_fields(entry, fields)
    _ensure_unique_hebrew_norm(session, entry.hebrew_norm, exclude_id=entry.id)
    entry.updated_at = datetime.utcnow()
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def delete_glossary_entry(session: Session, entry_id: int) -> bool:
    """Delete a glossary entry."""
    entry = session.get(GlossaryEntry, entry_id)
    if not entry:
        return False
    session.delete(entry)
    session.commit()
    return True


def add_missing_glossary_entries(
    session: Session,
    candidates: List[Dict[str, Any]],
    status: str,
    source: str,
) -> List[GlossaryEntry]:
    """Insert candidates whose hebrew_norm is not yet in the glossary.

    Each candidate is a dict of editable glossary fields with at least
    ``hebrew``; the first candidate wins for a given key. Existing entries are
    never modified. Inserts run in savepoints so a concurrent insert of the
    same key is skipped instead of failing the batch. Commits.
    """
    by_norm: Dict[str, Dict[str, Any]] = {}
    for candidate in candidates:
        hebrew_norm = normalize_hebrew(candidate.get("hebrew") or "")
        if hebrew_norm and hebrew_norm not in by_norm:
            by_norm[hebrew_norm] = candidate
    if not by_norm:
        return []

    existing: set[str] = set()
    norms = list(by_norm)
    for offset in range(0, len(norms), 500):
        chunk = norms[offset:offset + 500]
        existing.update(
            session.exec(
                select(GlossaryEntry.hebrew_norm).where(GlossaryEntry.hebrew_norm.in_(chunk))
            ).all()
        )

    created: List[GlossaryEntry] = []
    for hebrew_norm, candidate in by_norm.items():
        if hebrew_norm in existing:
            continue
        entry = GlossaryEntry(hebrew="", hebrew_norm="", hebrew_cons="")
        _apply_glossary_fields(entry, {**candidate, "status": status, "source": source})
        try:
            with session.begin_nested():
                session.add(entry)
        except IntegrityError:
            # Inserted concurrently by another task: keep the existing entry.
            continue
        created.append(entry)
    session.commit()
    return created


def _glossary_to_complete_condition():
    """Entries the LLM must complete: no transliteration yet, not rejected."""
    return (
        or_(GlossaryEntry.translit.is_(None), GlossaryEntry.translit == ""),
        GlossaryEntry.status != "rejected",
    )


def get_glossary_entries_to_complete(
    session: Session, limit: Optional[int] = None
) -> List[GlossaryEntry]:
    """Entries waiting for LLM completion, oldest first."""
    statement = (
        select(GlossaryEntry)
        .where(*_glossary_to_complete_condition())
        .order_by(GlossaryEntry.id)
    )
    if limit is not None:
        statement = statement.limit(limit)
    return list(session.exec(statement).all())


def count_glossary_entries_to_complete(session: Session) -> int:
    statement = select(func.count()).select_from(GlossaryEntry).where(
        *_glossary_to_complete_condition()
    )
    return int(session.exec(statement).one())


def fill_glossary_entry(
    session: Session, entry: GlossaryEntry, fields: Dict[str, Any]
) -> GlossaryEntry:
    """Set completed fields on an entry (no commit; ``hebrew`` is not editable here)."""
    if "hebrew" in fields:
        raise ValueError("fill_glossary_entry cannot change the Hebrew key")
    _apply_glossary_fields(entry, fields)
    entry.updated_at = datetime.utcnow()
    session.add(entry)
    return entry


def get_active_task_of_type(session: Session, task_type: str) -> Optional[Task]:
    """A pending or running task of the given type, if any."""
    statement = (
        select(Task)
        .where(Task.task_type == task_type, Task.status.in_(("pending", "running")))
        .order_by(Task.created_at)
    )
    return session.exec(statement).first()


def get_latest_task_of_type(session: Session, task_type: str) -> Optional[Task]:
    """Most recently created task of the given type, whatever its status."""
    statement = (
        select(Task)
        .where(Task.task_type == task_type)
        .order_by(Task.created_at.desc(), Task.id.desc())
    )
    return session.exec(statement).first()


def get_glossary_entries_by_keys(
    session: Session, norms: set[str], consonants: set[str], chunk_size: int = 500
) -> List[GlossaryEntry]:
    """Non-rejected entries whose ``hebrew_norm`` or ``hebrew_cons`` is in the given keys."""
    found: Dict[int, GlossaryEntry] = {}
    for column, keys in ((GlossaryEntry.hebrew_norm, sorted(norms)), (GlossaryEntry.hebrew_cons, sorted(consonants))):
        for index in range(0, len(keys), chunk_size):
            statement = select(GlossaryEntry).where(
                column.in_(keys[index:index + chunk_size]),
                GlossaryEntry.status != "rejected",
            )
            for entry in session.exec(statement).all():
                found[entry.id] = entry
    return [found[entry_id] for entry_id in sorted(found)]


# User preferences (always the signed-in user's own row)
def get_user_preference(session: Session, user_id: str) -> Optional[UserPreference]:
    return session.get(UserPreference, user_id)


def set_user_hebrew_display(
    session: Session, user_id: str, hebrew_display: Dict[str, Any]
) -> UserPreference:
    """Create or replace the user's Hebrew display settings."""
    preference = session.get(UserPreference, user_id)
    if preference is None:
        preference = UserPreference(user_id=user_id)
    preference.hebrew_display = hebrew_display
    preference.updated_at = datetime.utcnow()
    session.add(preference)
    session.commit()
    session.refresh(preference)
    return preference


def get_all_legacy_glossary_entries(session: Session) -> List[LegacyGlossaryEntry]:
    """Legacy transliteration glossary (read-only), ordered by standard form."""
    statement = select(LegacyGlossaryEntry).order_by(LegacyGlossaryEntry.standard)
    return list(session.exec(statement).all())


# Lesson CRUD
def _active_lesson_statement(statement):
    return statement.where(Lesson.deleted_at.is_(None))


def create_lesson(
    session: Session,
    title: str,
    filename: str,
    course_id: Optional[int] = None,
    date: Optional[datetime] = None,
    hebrew_year: Optional[str] = None,
    duration: Optional[float] = None,
    transcript: Optional[str] = None,
    corrected_transcript: Optional[str] = None,
    brief: Optional[str] = None,
    summary: Optional[str] = None,
    pdf_files: Optional[List[str]] = None,
    legacy_url: Optional[str] = None,
    theme_ids: Optional[List[int]] = None,
) -> Lesson:
    """Create a new lesson"""
    lesson = Lesson(
        title=title,
        filename=filename,
        course_id=course_id,
        date=date or datetime.now(),
        hebrew_year=hebrew_year,
        duration=duration,
        transcript=transcript,
        corrected_transcript=corrected_transcript,
        brief=brief,
        summary=summary,
        pdf_files=pdf_files,
        legacy_url=legacy_url,
    )
    if theme_ids:
        lesson.set_themes(theme_ids)
    session.add(lesson)
    session.commit()
    session.refresh(lesson)
    return lesson


def get_lesson(session: Session, lesson_id: int, include_deleted: bool = False) -> Optional[Lesson]:
    """Get lesson by ID"""
    lesson = session.get(Lesson, lesson_id)
    if lesson and lesson.deleted_at is not None and not include_deleted:
        return None
    return lesson


def get_all_lessons(
    session: Session,
    course_id: Optional[int] = None,
    course_ids: Optional[List[int]] = None,
    include_deleted: bool = False,
) -> List[Lesson]:
    """Get all lessons, optionally filtered by course(s), sorted by date (latest first)."""
    if course_ids:
        statement = select(Lesson).where(Lesson.course_id.in_(course_ids))
    elif course_id:
        statement = select(Lesson).where(Lesson.course_id == course_id)
    else:
        statement = select(Lesson)
    if not include_deleted:
        statement = _active_lesson_statement(statement)
    statement = statement.order_by(Lesson.date.desc())
    return list(session.exec(statement).all())


def get_lesson_list_lessons(
    session: Session,
    course_id: Optional[int] = None,
    course_ids: Optional[List[int]] = None,
    include_deleted: bool = False,
    only_deleted: bool = False,
) -> List[Lesson]:
    """Get lessons for list views without loading heavy transcript/content columns."""
    if course_ids:
        statement = select(Lesson).where(Lesson.course_id.in_(course_ids))
    elif course_id:
        statement = select(Lesson).where(Lesson.course_id == course_id)
    else:
        statement = select(Lesson)

    if only_deleted:
        statement = statement.where(Lesson.deleted_at.is_not(None))
    elif not include_deleted:
        statement = _active_lesson_statement(statement)
    statement = statement.order_by(
        Lesson.deleted_at.desc() if only_deleted else Lesson.date.desc()
    )

    statement = statement.options(
        load_only(
            Lesson.id,
            Lesson.title,
            Lesson.date,
            Lesson.hebrew_year,
            Lesson.course_id,
            Lesson.filename,
            Lesson.duration,
            Lesson.brief,
            Lesson.status,
            Lesson.process_status,
            Lesson.step_statuses,
            Lesson.deleted_at,
            Lesson.deleted_by,
            Lesson.themes_json,
        ),
        selectinload(Lesson.course).load_only(
            Course.id,
            Course.name,
            Course.description,
            Course.parent_id,
        ),
    )
    return list(session.exec(statement).all())


def update_lesson(
    session: Session,
    lesson_id: int,
    title: Optional[str] = None,
    filename: Optional[str] = None,
    course_id: Optional[int] = None,
    date: Optional[datetime] = None,
    hebrew_year: Optional[str] = None,
    duration: Optional[float] = None,
    transcript: Optional[List[dict]] = None,
    corrected_transcript: Optional[List[dict]] = None,
    edited_transcript: Optional[List[dict]] = None,
    brief: Optional[str] = None,
    summary: Optional[str] = None,
    process_status: Optional[str] = None,
    step_statuses: Optional[dict] = None,
    theme_ids: Optional[List[int]] = None,
    transcript_metadata: Optional[dict] = None,
    correction_metadata: Optional[dict] = None,
    summary_metadata: Optional[dict] = None,
    edited_metadata: Optional[dict] = None,
    pdf_files: Optional[List[str]] = None,
    legacy_url: Optional[str] = None,
) -> Optional[Lesson]:
    """Update a lesson"""
    lesson = get_lesson(session, lesson_id)
    if lesson:
        # title/corrected_transcript/edited_transcript/brief/summary are versioned.
        # They must be changed via services.versioning.update_content.
        if filename is not None:
            lesson.filename = filename
        if course_id is not None:
            lesson.course_id = course_id
        if date is not None:
            lesson.date = date
        if hebrew_year is not None:
            lesson.hebrew_year = hebrew_year
        if duration is not None:
            lesson.duration = duration
        if transcript is not None:
            lesson.transcript = transcript
        if process_status is not None:
            lesson.process_status = process_status
        if step_statuses is not None:
            lesson.step_statuses = step_statuses
        if theme_ids is not None:
            lesson.set_themes(theme_ids)
        if transcript_metadata is not None:
            lesson.transcript_metadata = transcript_metadata
        if correction_metadata is not None:
            lesson.correction_metadata = correction_metadata
        if summary_metadata is not None:
            lesson.summary_metadata = summary_metadata
        if edited_metadata is not None:
            lesson.edited_metadata = edited_metadata
        if pdf_files is not None:
            lesson.pdf_files = pdf_files
        if legacy_url is not None:
            lesson.legacy_url = legacy_url

        session.add(lesson)
        session.commit()
        session.refresh(lesson)
    return lesson


def delete_lesson(
    session: Session,
    lesson_id: int,
    deleted_by: Optional[str] = None,
) -> bool:
    """Soft-delete a lesson without removing its related content."""
    lesson = get_lesson(session, lesson_id)
    if not lesson:
        return False
    lesson.deleted_at = datetime.utcnow()
    lesson.deleted_by = deleted_by
    session.add(lesson)
    session.commit()
    session.refresh(lesson)
    return True


def restore_lesson(session: Session, lesson_id: int) -> Optional[Lesson]:
    """Restore a previously soft-deleted lesson."""
    lesson = get_lesson(session, lesson_id, include_deleted=True)
    if not lesson or lesson.deleted_at is None:
        return None
    lesson.deleted_at = None
    lesson.deleted_by = None
    session.add(lesson)
    session.commit()
    session.refresh(lesson)
    return lesson


def delete_content_versions(session: Session, lesson_id: int) -> int:
    """Delete all content versions for a lesson. Returns count deleted."""
    count_statement = select(func.count()).select_from(ContentVersion).where(ContentVersion.lesson_id == lesson_id)
    deleted_count = int(session.exec(count_statement).one() or 0)
    if deleted_count == 0:
        return 0
    session.exec(delete(ContentVersion).where(ContentVersion.lesson_id == lesson_id))
    # Ensure dependent rows are deleted before the lesson row is flushed.
    session.flush()
    return deleted_count


# LessonEditor CRUD
def get_lesson_editors(session: Session, lesson_id: int) -> List[LessonEditor]:
    """Get all editor assignments for a lesson."""
    statement = (
        select(LessonEditor)
        .where(LessonEditor.lesson_id == lesson_id)
        .order_by(LessonEditor.assigned_at)
    )
    return list(session.exec(statement).all())


def get_lesson_editors_for_lessons(session: Session, lesson_ids: List[int]) -> List[LessonEditor]:
    """Get editor assignments for multiple lessons."""
    if not lesson_ids:
        return []
    statement = (
        select(LessonEditor)
        .where(LessonEditor.lesson_id.in_(lesson_ids))
        .order_by(LessonEditor.lesson_id, LessonEditor.assigned_at)
    )
    return list(session.exec(statement).all())


def set_lesson_editors(
    session: Session,
    lesson_id: int,
    user_ids: List[str],
    assigned_by: Optional[str] = None,
) -> List[LessonEditor]:
    """Replace the full set of editors for a lesson (diff-based)."""
    existing = {e.user_id: e for e in get_lesson_editors(session, lesson_id)}
    target = set(user_ids)

    for uid in existing:
        if uid not in target:
            session.delete(existing[uid])

    for uid in target:
        if uid not in existing:
            session.add(LessonEditor(
                lesson_id=lesson_id,
                user_id=uid,
                assigned_by=assigned_by,
            ))

    session.flush()
    return get_lesson_editors(session, lesson_id)


def delete_lesson_editors(session: Session, lesson_id: int) -> int:
    """Delete all editor assignments for a lesson. Returns count deleted."""
    editors = get_lesson_editors(session, lesson_id)
    for e in editors:
        session.delete(e)
    return len(editors)


# LessonSource CRUD
def get_lesson_sources(session: Session, lesson_id: int) -> List[LessonSource]:
    """Get all sources for a lesson, ordered by paragraph_index then id."""
    statement = (
        select(LessonSource)
        .where(LessonSource.lesson_id == lesson_id)
        .order_by(LessonSource.paragraph_index, LessonSource.id)
    )
    return list(session.exec(statement).all())


def get_lesson_sources_by_paragraph(
    session: Session, lesson_id: int, paragraph_index: int
) -> List[LessonSource]:
    """Get all sources for a specific paragraph of a lesson."""
    statement = (
        select(LessonSource)
        .where(
            LessonSource.lesson_id == lesson_id,
            LessonSource.paragraph_index == paragraph_index,
        )
        .order_by(LessonSource.id)
    )
    return list(session.exec(statement).all())


def create_lesson_source(session: Session, **kwargs) -> LessonSource:
    """Create a single lesson source row."""
    source = LessonSource(**kwargs)
    session.add(source)
    return source


def bulk_create_lesson_sources(
    session: Session, sources: List[dict]
) -> List[LessonSource]:
    """Bulk-insert lesson sources. Caller must commit."""
    objs = [LessonSource(**s) for s in sources]
    session.add_all(objs)
    return objs


def delete_lesson_sources(session: Session, lesson_id: int) -> int:
    """Delete all sources for a lesson. Returns count deleted."""
    sources = get_lesson_sources(session, lesson_id)
    count = len(sources)
    for s in sources:
        session.delete(s)
    return count


def delete_lesson_sources_by_paragraph(
    session: Session, lesson_id: int, paragraph_index: int
) -> int:
    """Delete sources for a specific paragraph. Returns count deleted."""
    sources = get_lesson_sources_by_paragraph(session, lesson_id, paragraph_index)
    count = len(sources)
    for s in sources:
        session.delete(s)
    return count


def update_lesson_source(
    session: Session, source_id: int, **kwargs
) -> Optional[LessonSource]:
    """Update specific fields of a lesson source."""
    source = session.get(LessonSource, source_id)
    if not source:
        return None
    for key, value in kwargs.items():
        if value is not None:
            setattr(source, key, value)
    session.add(source)
    return source


# Task CRUD
def create_task(
    session: Session,
    task_type: str,
    parameters: Optional[dict] = None,
    status: str = "pending",
    created_by_id: Optional[str] = None,
) -> Task:
    """Create a new task"""
    from datetime import datetime

    task = Task(
        task_type=task_type,
        status=status,
        parameters=parameters,
        created_by_id=created_by_id,
        created_at=datetime.utcnow(),
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def get_task(session: Session, task_id: int) -> Optional[Task]:
    """Get task by ID"""
    return session.get(Task, task_id)


def get_all_tasks(session: Session) -> List[Task]:
    """Get all tasks"""
    statement = select(Task).order_by(Task.created_at.desc())
    return list(session.exec(statement).all())


def update_task(
    session: Session,
    task_id: int,
    status: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    duration: Optional[float] = None,
    result: Optional[dict] = None,
    error: Optional[str] = None,
) -> Optional[Task]:
    """Update task details"""
    task = session.get(Task, task_id)
    if not task:
        return None

    if status is not None:
        task.status = status
    if start_date is not None:
        task.start_date = start_date
    if end_date is not None:
        task.end_date = end_date
    if duration is not None:
        task.duration = duration
    if result is not None:
        task.result = result
    if error is not None:
        task.error = error

    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def delete_task(session: Session, task_id: int) -> bool:
    """Delete a task"""
    task = session.get(Task, task_id)
    if task:
        session.delete(task)
        session.commit()
        return True
    return False


# SefariaCache CRUD
def get_sefaria_cache_by_slugs(session: Session, slugs: List[str]) -> List[SefariaCache]:
    """Get cached Sefaria entries for a list of standard slugs (batch lookup)."""
    if not slugs:
        return []
    statement = select(SefariaCache).where(SefariaCache.standard_slug.in_(slugs))
    return list(session.exec(statement).all())


def get_sefaria_cache_by_slug(session: Session, standard_slug: str) -> Optional[SefariaCache]:
    """Get a cached Sefaria entry by its standard slug."""
    statement = select(SefariaCache).where(SefariaCache.standard_slug == standard_slug)
    return session.exec(statement).first()


def get_all_sefaria_cache(session: Session) -> List[SefariaCache]:
    """Get all cached Sefaria entries."""
    statement = select(SefariaCache).order_by(SefariaCache.fetched_at.desc())
    return list(session.exec(statement).all())


def create_sefaria_cache(
    session: Session,
    standard_slug: str,
    type: Optional[str] = None,
    work: Optional[str] = None,
    ref: Optional[str] = None,
    he_ref: Optional[str] = None,
    text_english: Optional[str] = None,
    text_hebrew: Optional[str] = None,
) -> SefariaCache:
    """Create a new Sefaria cache entry."""
    entry = SefariaCache(
        standard_slug=standard_slug,
        type=type,
        work=work,
        ref=ref,
        he_ref=he_ref,
        text_english=text_english,
        text_hebrew=text_hebrew,
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def upsert_sefaria_cache(
    session: Session,
    standard_slug: str,
    type: Optional[str] = None,
    work: Optional[str] = None,
    ref: Optional[str] = None,
    he_ref: Optional[str] = None,
    text_english: Optional[str] = None,
    text_hebrew: Optional[str] = None,
) -> SefariaCache:
    """Create or update a Sefaria cache entry by standard_slug."""
    existing = get_sefaria_cache_by_slug(session, standard_slug)
    if existing:
        if type is not None:
            existing.type = type
        if work is not None:
            existing.work = work
        if ref is not None:
            existing.ref = ref
        if he_ref is not None:
            existing.he_ref = he_ref
        if text_english is not None:
            existing.text_english = text_english
        if text_hebrew is not None:
            existing.text_hebrew = text_hebrew
        existing.fetched_at = datetime.utcnow()
        session.add(existing)
        session.commit()
        session.refresh(existing)
        return existing
    return create_sefaria_cache(
        session, standard_slug=standard_slug, type=type, work=work,
        ref=ref, he_ref=he_ref, text_english=text_english, text_hebrew=text_hebrew,
    )


def delete_sefaria_cache(session: Session, cache_id: int) -> bool:
    """Delete a Sefaria cache entry."""
    entry = session.get(SefariaCache, cache_id)
    if entry:
        session.delete(entry)
        session.commit()
        return True
    return False

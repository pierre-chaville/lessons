"""Database access for lessons, their assigned editors and their content versions."""

from datetime import datetime
from typing import List, Optional

from sqlalchemy import delete
from sqlalchemy.orm import load_only, selectinload
from sqlmodel import Session, func, select

from app.models import ContentVersion, Course, Lesson, LessonEditor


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
        # They must be changed via services.shared.versioning.update_content.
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


def get_lesson_editors(session: Session, lesson_id: int) -> List[LessonEditor]:
    """Get all editor assignments for a lesson."""
    statement = (
        select(LessonEditor)
        .where(LessonEditor.lesson_id == lesson_id)
        .order_by(LessonEditor.assigned_at)
    )
    return list(session.exec(statement).all())


def is_lesson_editor(session: Session, lesson_id: int, user_id: str) -> bool:
    """Whether the user is assigned to the lesson as editor."""
    statement = select(LessonEditor.id).where(
        LessonEditor.lesson_id == lesson_id, LessonEditor.user_id == user_id
    )
    return session.exec(statement).first() is not None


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

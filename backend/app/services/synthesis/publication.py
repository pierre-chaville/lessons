"""Finished syntheses, as shown to readers (AGENTS.md › Access Control › Syntheses).

Only the current version of `ready` booklets, and only the lesson paragraphs that
its text cites: nothing else about the booklet.
"""

from sqlmodel import Session, col, select

from app.utils.hashid import encode_id
from app.models import Booklet, BookletStatus, BookletSynthesis, BookletType, Lesson, SynthesisSection
from app.schemas.synthesis import (
    PublishedChapter,
    PublishedSection,
    PublishedSynthesis,
    PublishedSynthesisList,
    PublishedSynthesisSummary,
    SynthesisLessonReference,
)
from app.services.glossary.hebrew_terms import find_hebrew_terms
from app.services.synthesis.planning import SynthesisNotFoundError, get_chapters, get_sections, get_version
from app.services.synthesis.citations import build_citations


def _published_query():
    has_text = (
        select(SynthesisSection.id)
        .where(
            SynthesisSection.synthesis_id == BookletSynthesis.id,
            col(SynthesisSection.chapter_id).is_not(None),
            SynthesisSection.content != "",
        )
        .exists()
    )
    return (
        select(Booklet, BookletSynthesis)
        .join(BookletSynthesis, BookletSynthesis.booklet_id == Booklet.id)
        .where(
            Booklet.status == BookletStatus.READY,
            Booklet.booklet_type == BookletType.SYNTHESIS,
            BookletSynthesis.is_current == True,  # noqa: E712
            has_text,
        )
    )


def list_published(session: Session) -> PublishedSynthesisList:
    rows = session.exec(
        _published_query().order_by(col(BookletSynthesis.updated_at).desc(), col(Booklet.id).desc())
    ).all()
    items = [
        PublishedSynthesisSummary(
            booklet_id=booklet.id, title=version.title or booklet.title, updated_at=version.updated_at
        )
        for booklet, version in rows
    ]
    return PublishedSynthesisList(
        items=items, hebrew_terms=find_hebrew_terms(session, [item.title for item in items])
    )


def get_published(session: Session, booklet_id: int) -> PublishedSynthesis:
    """A finished synthesis, or SynthesisNotFoundError."""
    row = session.exec(_published_query().where(Booklet.id == booklet_id)).first()
    if row is None:
        raise SynthesisNotFoundError("Synthesis not found")
    return build_document(session, *row)


def get_version_document(session: Session, booklet_id: int, version_id: int) -> PublishedSynthesis:
    """Any version, finished or not: for the people who make the synthesis."""
    version = get_version(session, booklet_id, version_id)
    return build_document(session, session.get_one(Booklet, booklet_id), version)


def build_document(session: Session, booklet: Booklet, version: BookletSynthesis) -> PublishedSynthesis:
    """Written sections of a version, in the order of the plan, and the paragraphs they cite."""
    sections = [section for section in get_sections(session, version.id) if section.content]
    chapters = [
        PublishedChapter(
            id=chapter.id,
            title=chapter.title,
            sections=[
                PublishedSection(id=section.id, title=section.title, content=section.content)
                for section in sections
                if section.chapter_id == chapter.id
            ],
        )
        for chapter in get_chapters(session, version.id)
    ]
    chapters = [chapter for chapter in chapters if chapter.sections]
    title = version.title or booklet.title
    citations = build_citations(
        session, [section.content for chapter in chapters for section in chapter.sections]
    )
    lesson_ids = {citation.lesson_id for citation in citations if citation.lesson_id is not None}
    lessons = session.exec(
        select(Lesson.id, Lesson.title).where(col(Lesson.id).in_(lesson_ids)).order_by(col(Lesson.id))
    ).all()
    texts = [title, *(citation.text or "" for citation in citations)]
    for chapter in chapters:
        texts.append(chapter.title)
        for section in chapter.sections:
            texts += [section.title, section.content]
    return PublishedSynthesis(
        booklet_id=booklet.id,
        title=title,
        updated_at=version.updated_at,
        chapters=chapters,
        citations=citations,
        lessons=[
            SynthesisLessonReference(id=lesson_id, hashid=encode_id(lesson_id), title=lesson_title)
            for lesson_id, lesson_title in lessons
        ],
        hebrew_terms=find_hebrew_terms(session, texts),
    )

"""Last step of the synthesis of a booklet: writing the text of the sections.

One LLM call per section, in parallel. Each section is saved as soon as it is
written, so that launching the step again only writes the missing ones.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from sqlmodel import Session

from app.models import BookletSynthesis, LessonIdea, SynthesisChapter, SynthesisSection, Task
from app.schemas.synthesis import (
    SectionText,
    SynthesisParagraph,
    SynthesisSectionTextUpdate,
    SynthesisVersionResponse,
    SynthesisWriteRequest,
)
from app.services.shared.audit import log_event
from app.services.shared.llm_utils import get_prompt_llm, invoke_structured_with_retry
from app.services.synthesis.planning import (
    WRITE_TASK_TYPE,
    SynthesisConflictError,
    SynthesisError,
    SynthesisNotFoundError,
    copy_version,
    ensure_no_active_step,
    get_chapters,
    get_ideas,
    get_sections,
    get_version,
    get_version_detail,
    json_lines,
    launch_step,
    lock_editable_booklet,
    ordered_sections,
    place_sections,
    step_config,
)
from app.services.synthesis.citations import (
    CitableParagraph,
    count_uncited_paragraphs,
    load_citable_paragraphs,
    make_reference,
    normalize_citations,
)

logger = logging.getLogger(__name__)

MAX_CONCURRENT_SECTIONS = 10


@dataclass(frozen=True)
class SectionJob:
    """Everything needed to write a section without reading the database."""

    section_id: int
    title: str
    content_revision: int
    prompt: str
    references: frozenset[str]


def _planned_sections(
    chapters: Sequence[SynthesisChapter], sections: Sequence[SynthesisSection]
) -> list[SynthesisSection]:
    return [section for section in ordered_sections(chapters, sections) if section.chapter_id is not None]


def _find_section(session: Session, version_id: int, section_id: int) -> SynthesisSection:
    section = session.get(SynthesisSection, section_id, populate_existing=True)
    if section is None or section.synthesis_id != version_id:
        raise SynthesisNotFoundError("Synthesis section not found")
    return section


def _idea_references(idea: LessonIdea) -> list[str]:
    return [make_reference(idea.extraction_id, paragraph_id) for paragraph_id in idea.paragraph_ids]


def _section_paragraphs(
    ideas: Sequence[LessonIdea], paragraphs: dict[str, CitableParagraph]
) -> list[CitableParagraph]:
    """Paragraphs cited by the ideas, in the order of the lessons."""
    cited = {reference for idea in ideas for reference in _idea_references(idea)}
    return [paragraph for reference, paragraph in paragraphs.items() if reference in cited]


# ── Writing ───────────────────────────────────────────────────────────────────


def build_section_prompt(
    prompt: str,
    version: BookletSynthesis,
    chapters: Sequence[SynthesisChapter],
    planned: Sequence[SynthesisSection],
    section: SynthesisSection,
    ideas: Sequence[LessonIdea],
    paragraphs: Sequence[CitableParagraph],
) -> str:
    """Configured prompt, then the plan, the neighbouring sections, the ideas and the paragraphs."""
    outline: list[str] = []
    for number, chapter in enumerate(chapters, start=1):
        outline.append(f"{number}. {chapter.title}")
        for other in planned:
            if other.chapter_id == chapter.id:
                marker = "  <- section à rédiger" if other.id == section.id else ""
                outline.append(f"   - {other.title}{marker}")
    index = next(i for i, other in enumerate(planned) if other.id == section.id)
    neighbours = [
        f"- {label}: {planned[i].title}. {planned[i].summary}".rstrip()
        for label, i in (("Section précédente", index - 1), ("Section suivante", index + 1))
        if 0 <= i < len(planned)
    ]
    available = {paragraph.reference for paragraph in paragraphs}
    ideas_text = json_lines(
        {
            "title": idea.title,
            "summary": idea.summary,
            "references": [reference for reference in _idea_references(idea) if reference in available],
        }
        for idea in ideas
    )
    paragraphs_text = "\n\n".join(f"[{paragraph.reference}] {paragraph.text}" for paragraph in paragraphs)
    angle_text = f"Angle de la synthèse: {version.angle}\n\n" if version.angle else ""
    neighbours_text = (
        "Sections voisines, à ne pas répéter:\n" + "\n".join(neighbours) + "\n\n" if neighbours else ""
    )
    return (
        f"{prompt.strip()}\n\n{angle_text}"
        f"Plan de la synthèse « {version.title or ''} »:\n" + "\n".join(outline) + "\n\n"
        f"Section à rédiger: {section.title}\n{section.summary}\n\n"
        f"{neighbours_text}"
        f"Idées de la section (une par ligne):\n{ideas_text}\n\n"
        "Paragraphes des cours, précédés de leur référence. Dans le texte, citez-les en recopiant "
        f"la référence entre crochets, par exemple [{paragraphs[0].reference}]:\n\n{paragraphs_text}"
    )


def _content_report(content: str, unknown_references: int) -> dict[str, int]:
    return {
        "unknown_references": unknown_references,
        "uncited_paragraphs": count_uncited_paragraphs(content),
    }


def _set_content(section: SynthesisSection, content: str, report: dict[str, int], is_edited: bool) -> None:
    section.content = content
    section.content_report = report
    section.content_revision += 1
    section.is_edited = is_edited


def _save_section(
    session: Session, booklet_id: int, version_id: int, job: SectionJob, text: str, metadata: dict[str, Any]
) -> dict[str, int]:
    content, unknown = normalize_citations(text.strip(), job.references)
    if not content:
        raise SynthesisError("The LLM returned an empty text")
    lock_editable_booklet(session, booklet_id)
    version = get_version(session, booklet_id, version_id)
    section = _find_section(session, version_id, job.section_id)
    if section.content_revision != job.content_revision:
        raise SynthesisError("The section was edited while it was being written: the edited text is kept")
    report = _content_report(content, unknown)
    _set_content(section, content, report, is_edited=False)
    version.generation_metadata = {**version.generation_metadata, "write": metadata}
    version.updated_at = datetime.utcnow()
    session.add(section)
    session.add(version)
    session.commit()
    return report


async def write_sections_async(
    session: Session, booklet_id: int, version_id: int, options: SynthesisWriteRequest
) -> dict[str, Any]:
    """Write one section again, or all the sections of the plan that have no text."""
    version = get_version(session, booklet_id, version_id)
    chapters = get_chapters(session, version_id)
    planned = _planned_sections(chapters, get_sections(session, version_id))
    targets = [
        section
        for section in planned
        if (not section.content if options.section_id is None else section.id == options.section_id)
    ]
    if not targets:
        raise SynthesisError("There is no section to write")
    config = step_config("writing")
    llm, metadata = get_prompt_llm(session, config, "synthesis", options.use_flex)
    metadata = {**metadata, "prompt": config["prompt"]}
    ideas_by_id = {idea.id: idea for idea, _ in get_ideas(session, version.extraction_ids)}
    paragraphs = load_citable_paragraphs(session, version.extraction_ids)

    failures: list[dict[str, Any]] = []
    jobs: list[SectionJob] = []

    def add_failure(section_id: int, title: str, error: Exception | str) -> None:
        logger.warning("Synthesis version %s: section %s not written: %s", version_id, section_id, error)
        failures.append({"section_id": section_id, "title": title, "error": str(error)})

    for section in targets:
        ideas = [ideas_by_id[idea_id] for idea_id in section.idea_ids if idea_id in ideas_by_id]
        sources = _section_paragraphs(ideas, paragraphs)
        if not sources:
            add_failure(section.id, section.title, "The lesson paragraphs of this section no longer exist")
            continue
        jobs.append(
            SectionJob(
                section_id=section.id,
                title=section.title,
                content_revision=section.content_revision,
                prompt=build_section_prompt(
                    config["prompt"], version, chapters, planned, section, ideas, sources
                ),
                references=frozenset(paragraph.reference for paragraph in sources),
            )
        )
    version_number = version.version_number
    # Do not keep a transaction open during the LLM calls.
    session.commit()

    totals = {"unknown_references": 0, "uncited_paragraphs": 0}
    written = 0
    # Set when the synthesis can no longer be changed: the remaining calls would be useless.
    conflict: SynthesisConflictError | None = None
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_SECTIONS)

    async def write(job: SectionJob) -> None:
        nonlocal conflict, written
        async with semaphore:
            if conflict:
                return
            try:
                result = await invoke_structured_with_retry(llm, SectionText, job.prompt)
                # No await below: the sections share the session but are saved one at a time.
                report = _save_section(session, booklet_id, version_id, job, result.text, metadata)
            except SynthesisConflictError as error:
                session.rollback()
                conflict = error
            except Exception as error:
                session.rollback()
                add_failure(job.section_id, job.title, error)
            else:
                written += 1
                for key, value in report.items():
                    totals[key] += value

    await asyncio.gather(*(write(job) for job in jobs))
    if conflict:
        raise conflict
    if not written:
        raise SynthesisError(f"No section could be written: {failures[0]['error']}")
    logger.info("Synthesis version %s: %s sections written, %s failed", version_id, written, len(failures))
    return {
        "version_id": version_id,
        "version_number": version_number,
        "sections_written": written,
        "sections_failed": failures,
        "validation": totals,
    }


def run_writing_task(session: Session, parameters: dict[str, Any]) -> dict[str, Any]:
    """Run a writing task (worker)."""
    return asyncio.run(
        write_sections_async(
            session,
            parameters["booklet_id"],
            parameters["version_id"],
            SynthesisWriteRequest.model_validate(parameters),
        )
    )


def _copy_with_plan(
    session: Session, source: BookletSynthesis, chapters: Sequence[SynthesisChapter], created_by_id: str | None
) -> BookletSynthesis:
    """New current version with the same plan and no text."""
    sections = get_sections(session, source.id)
    copy, copies = copy_version(session, source, {section.id: section for section in sections}, created_by_id)
    copy.title = source.title
    for chapter in chapters:
        row = SynthesisChapter(
            synthesis_id=copy.id, position=chapter.position, title=chapter.title, summary=chapter.summary
        )
        session.add(row)
        session.flush()
        place_sections(session, [copies[s.id] for s in sections if s.chapter_id == chapter.id], row.id)
    place_sections(session, [copies[s.id] for s in sections if s.chapter_id is None], None)
    session.flush()
    return copy


def launch_writing(
    session: Session, booklet_id: int, version_id: int, options: SynthesisWriteRequest, actor: dict[str, Any]
) -> Task:
    lock_editable_booklet(session, booklet_id)
    ensure_no_active_step(session, booklet_id)
    version = get_version(session, booklet_id, version_id)
    chapters = get_chapters(session, version_id)
    planned = _planned_sections(chapters, get_sections(session, version_id))
    if not planned:
        raise SynthesisError("This version has no plan")
    if options.section_id is not None:
        if _find_section(session, version_id, options.section_id).chapter_id is None:
            raise SynthesisError("This section is not in the plan")
    elif options.rewrite_all:
        # The existing texts, with their manual edits, stay in the previous version.
        version_id = _copy_with_plan(session, version, chapters, actor.get("sub")).id
    elif all(section.content for section in planned):
        raise SynthesisError("There is no section to write")
    parameters = {**options.model_dump(exclude={"rewrite_all"}), "version_id": version_id}
    return launch_step(session, booklet_id, WRITE_TASK_TYPE, parameters, actor)


# ── Manual edits ──────────────────────────────────────────────────────────────


def get_section_paragraphs(
    session: Session, booklet_id: int, version_id: int, section_id: int
) -> list[SynthesisParagraph]:
    """Lesson paragraphs behind the ideas of a section: the ones its text can cite."""
    version = get_version(session, booklet_id, version_id)
    section = _find_section(session, version_id, section_id)
    ideas = [idea for idea, _ in get_ideas(session, version.extraction_ids) if idea.id in section.idea_ids]
    paragraphs = load_citable_paragraphs(session, list(dict.fromkeys(idea.extraction_id for idea in ideas)))
    return [SynthesisParagraph(**p._asdict()) for p in _section_paragraphs(ideas, paragraphs)]


def update_section_text(
    session: Session,
    booklet_id: int,
    version_id: int,
    section_id: int,
    data: SynthesisSectionTextUpdate,
    actor: dict[str, Any],
) -> SynthesisVersionResponse:
    """Save the text of a section edited by hand. An empty text means "not written"."""
    lock_editable_booklet(session, booklet_id)
    version = get_version(session, booklet_id, version_id)
    section = _find_section(session, version_id, section_id)
    if section.content_revision != data.content_revision:
        raise SynthesisConflictError("This section was changed in the meantime: reload it")
    # A manual edit can cite any paragraph of the lessons of this version.
    allowed = load_citable_paragraphs(session, version.extraction_ids)
    content, unknown = normalize_citations(data.content, allowed)
    content = content.strip()
    _set_content(section, content, _content_report(content, unknown), is_edited=bool(content))
    version.updated_at = datetime.utcnow()
    session.add(section)
    session.add(version)
    log_event(
        session=session,
        actor=actor,
        entity_type="booklet",
        entity_id=str(booklet_id),
        action="synthesis.section_updated",
        payload={
            "version_id": version_id,
            "version_number": version.version_number,
            "section_id": section_id,
        },
    )
    session.commit()
    return get_version_detail(session, booklet_id, version_id)

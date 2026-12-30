"""Multi-document synthesis of a booklet: grouping of the lesson ideas and plan.

The first two LLM steps, each configured in ``config.synthesis`` (the last one, writing,
is in ``services/synthesis/writing.py``):

1. ``group``: the ideas of all the lessons are sorted into groups. Always creates a
   new version.
2. ``plan``: the groups are arranged in chapters. Completes the version when it has
   no plan yet, otherwise creates a new version from the same groups.

Everything the LLM returns is checked in code: every idea belongs to at most one
group and every group appears at most once in the plan. What was forgotten is sent
to one repair call; what is still missing is shown to the user.
"""

import asyncio
from collections.abc import Iterable, Sequence
from datetime import datetime
import json
import logging
import math
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, col, select

from app import crud
from app.config import load_config
from app.utils.hashid import encode_id
from app.models import (
    TASK_ORIGIN_BOOKLET,
    Booklet,
    BookletItem,
    BookletItemType,
    BookletStatus,
    BookletSynthesis,
    BookletType,
    Lesson,
    LessonIdea,
    LessonIdeaExtraction,
    SynthesisChapter,
    SynthesisSection,
    Task,
)
from app.schemas.synthesis import (
    AssignmentResult,
    BookletSynthesisOverview,
    GroupedIdeasResult,
    IdeaGroup,
    PlanChapter,
    PlanResult,
    SynthesisChapterResponse,
    SynthesisGroupRequest,
    SynthesisIdeaResponse,
    SynthesisLessonReference,
    SynthesisLessonStatus,
    SynthesisPlanRequest,
    SynthesisPlanUpdate,
    SynthesisSectionResponse,
    SynthesisSectionUpdate,
    SynthesisTaskStatus,
    SynthesisVersionResponse,
    SynthesisVersionSummary,
)
from app.services.shared.audit import log_event
from app.services.shared.edited_transcript import edited_transcript_markdown
from app.services.glossary.hebrew_terms import find_hebrew_terms
from app.services.lesson_ideas import IDEAS_TASK_TYPE, build_paragraphs, compute_source_hash
from app.services.shared.llm_utils import get_prompt_llm, invoke_structured_with_retry
from app.services.synthesis.citations import build_citations

logger = logging.getLogger(__name__)

GROUP_TASK_TYPE = "synthesis_group"
PLAN_TASK_TYPE = "synthesis_plan"
WRITE_TASK_TYPE = "synthesis_write"
SYNTHESIS_TASK_TYPES = frozenset({GROUP_TASK_TYPE, PLAN_TASK_TYPE, WRITE_TASK_TYPE})
ACTIVE_TASK_STATUSES = ("pending", "running")

# Average length of a section (300 to 500 words).
WORDS_PER_SECTION = 400
# A group with fewer ideas than this on average is not worth a section.
MIN_IDEAS_PER_GROUP = 2


class SynthesisError(Exception):
    """The request or the LLM output cannot be used."""


class SynthesisNotFoundError(SynthesisError):
    """The booklet or the version does not exist."""


class SynthesisConflictError(SynthesisError):
    """The booklet or the version is not in a state that allows the change."""


# ── Access to the booklet and its versions ────────────────────────────────────


def _get_booklet(session: Session, booklet_id: int) -> Booklet:
    booklet = session.get(Booklet, booklet_id)
    if booklet is None:
        raise SynthesisNotFoundError("Booklet not found")
    return booklet


def lock_editable_booklet(session: Session, booklet_id: int) -> Booklet:
    """Booklet row locked until the end of the transaction, if its synthesis can be changed."""
    booklet = session.exec(
        select(Booklet)
        .where(Booklet.id == booklet_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if booklet is None:
        raise SynthesisNotFoundError("Booklet not found")
    if booklet.booklet_type != BookletType.SYNTHESIS:
        raise SynthesisConflictError("This booklet is not a synthesis")
    if booklet.status != BookletStatus.DRAFT:
        raise SynthesisConflictError("The synthesis is locked in ready/archived status")
    return booklet


def get_version(session: Session, booklet_id: int, version_id: int) -> BookletSynthesis:
    version = session.get(BookletSynthesis, version_id, populate_existing=True)
    if version is None or version.booklet_id != booklet_id:
        raise SynthesisNotFoundError("Synthesis version not found")
    return version


def get_chapters(session: Session, version_id: int) -> list[SynthesisChapter]:
    return list(
        session.exec(
            select(SynthesisChapter)
            .where(SynthesisChapter.synthesis_id == version_id)
            .order_by(col(SynthesisChapter.position), col(SynthesisChapter.id))
        ).all()
    )


def get_sections(session: Session, version_id: int) -> list[SynthesisSection]:
    return list(
        session.exec(
            select(SynthesisSection)
            .where(SynthesisSection.synthesis_id == version_id)
            .order_by(col(SynthesisSection.position), col(SynthesisSection.id))
        ).all()
    )


def _included_lesson_ids(session: Session, booklet_id: int) -> list[int]:
    rows = session.exec(
        select(BookletItem.lesson_id)
        .where(
            BookletItem.booklet_id == booklet_id,
            BookletItem.item_type == BookletItemType.LESSON,
            BookletItem.is_included == True,  # noqa: E712
        )
        .order_by(col(BookletItem.position), col(BookletItem.id))
    ).all()
    return list(dict.fromkeys(lesson_id for lesson_id in rows if lesson_id is not None))


def _current_extractions(session: Session, lesson_ids: Sequence[int]) -> dict[int, tuple[int, str]]:
    """Current idea extraction of each lesson: lesson id -> (extraction id, source hash)."""
    rows = session.exec(
        select(LessonIdeaExtraction.id, LessonIdeaExtraction.lesson_id, LessonIdeaExtraction.source_hash).where(
            col(LessonIdeaExtraction.lesson_id).in_(lesson_ids),
            LessonIdeaExtraction.is_current == True,  # noqa: E712
        )
    ).all()
    return {lesson_id: (extraction_id, source_hash) for extraction_id, lesson_id, source_hash in rows}


def get_ideas(session: Session, extraction_ids: Sequence[int]) -> list[tuple[LessonIdea, int]]:
    """Ideas of the extractions with their lesson id, in the order of the extractions."""
    rows = session.exec(
        select(LessonIdea, LessonIdeaExtraction.lesson_id)
        .join(LessonIdeaExtraction, LessonIdeaExtraction.id == LessonIdea.extraction_id)
        .where(col(LessonIdea.extraction_id).in_(extraction_ids))
    ).all()
    rank = {extraction_id: index for index, extraction_id in enumerate(extraction_ids)}
    return sorted(
        ((idea, lesson_id) for idea, lesson_id in rows),
        key=lambda row: (rank[row[0].extraction_id], row[0].position),
    )


# ── Validation of the LLM output ──────────────────────────────────────────────


def suggest_group_range(target_words: int, ideas_count: int) -> tuple[int, int]:
    """Number of groups for a target length, limited by the number of ideas."""
    target = min(target_words / WORDS_PER_SECTION, ideas_count / MIN_IDEAS_PER_GROUP)
    minimum = max(1, math.floor(target * 0.8))
    return minimum, max(minimum, math.ceil(target * 1.2))


def suggest_chapter_range(groups_count: int) -> tuple[int, int]:
    """Number of chapters: 4 to 8 sections each."""
    minimum = max(1, groups_count // 8)
    return minimum, max(minimum, math.ceil(groups_count / 4))


def _keep_first(ids: Iterable[int], allowed: set[int], seen: set[int], report: dict[str, int]) -> list[int]:
    """Known ids that were not used before; the others are counted in the report."""
    kept: list[int] = []
    for value in ids:
        if value not in allowed:
            report["unknown_ids"] += 1
        elif value in seen:
            report["duplicate_ids"] += 1
        else:
            seen.add(value)
            kept.append(value)
    return kept


def validate_groups(
    result: GroupedIdeasResult, idea_numbers: set[int]
) -> tuple[list[IdeaGroup], list[int], dict[str, int]]:
    """Usable groups, ideas without group, and a report of what was removed."""
    report = {"unknown_ids": 0, "duplicate_ids": 0}
    seen: set[int] = set()
    groups: list[IdeaGroup] = []
    for raw in result.groups:
        title = raw.title.strip()
        if not title:
            continue
        idea_ids = _keep_first(raw.idea_ids, idea_numbers, seen, report)
        if idea_ids:
            groups.append(IdeaGroup(title=title, summary=raw.summary.strip(), idea_ids=idea_ids))
    if not groups:
        raise SynthesisError("The LLM returned no usable group")
    return groups, sorted(idea_numbers - seen), report


def validate_plan(
    result: PlanResult, group_numbers: set[int]
) -> tuple[list[PlanChapter], list[int], dict[str, int]]:
    """Usable chapters, groups that are not in the plan, and a report of what was removed."""
    report = {"unknown_ids": 0, "duplicate_ids": 0}
    seen: set[int] = set()
    chapters: list[PlanChapter] = []
    for raw in result.chapters:
        title = raw.title.strip()
        if not title:
            continue
        indices = _keep_first(raw.group_indices, group_numbers, seen, report)
        if indices:
            chapters.append(PlanChapter(title=title, summary=raw.summary.strip(), group_indices=indices))
    if not chapters:
        raise SynthesisError("The LLM returned no usable chapter")
    return chapters, sorted(group_numbers - seen), report


def json_lines(rows: Iterable[dict[str, Any]]) -> str:
    return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)


async def _place_missing(
    llm: Any, items: Sequence[dict[str, Any]], targets: Sequence[dict[str, Any]], task: str
) -> dict[int, int]:
    """Ask the LLM once where to put forgotten items: item id -> target id.

    The main result is already usable: a failure here only leaves the items unplaced.
    """
    prompt = (
        f"{task}\n"
        "Pour chaque élément, donnez item_id et le target_id de la destination la plus proche par le thème. "
        "Utilisez uniquement les identifiants fournis, et placez tous les éléments.\n\n"
        f"Destinations:\n{json_lines(targets)}\n\n"
        f"Éléments à placer:\n{json_lines(items)}"
    )
    try:
        result = await invoke_structured_with_retry(llm, AssignmentResult, prompt)
    except Exception as error:
        logger.warning("Repair call failed, %s item(s) left unplaced: %s", len(items), error)
        return {}
    item_ids = {item["item_id"] for item in items}
    target_ids = {target["target_id"] for target in targets}
    placed: dict[int, int] = {}
    for assignment in result.assignments:
        if assignment.item_id in item_ids and assignment.target_id in target_ids:
            placed.setdefault(assignment.item_id, assignment.target_id)
    return placed


# ── Step 1: grouping ──────────────────────────────────────────────────────────


def step_config(step: str) -> dict[str, Any]:
    config = (load_config().get("synthesis") or {}).get(step) or {}
    if not (config.get("prompt") or "").strip():
        raise SynthesisError(f"No prompt configured in config.synthesis.{step}")
    return config


def build_group_prompt(
    prompt: str,
    angle: str | None,
    group_range: tuple[int, int],
    ideas: Sequence[tuple[LessonIdea, int]],
    lesson_titles: dict[int, str],
) -> str:
    """Configured prompt, then the options and the ideas, numbered from 1."""
    lesson_numbers = {
        lesson_id: number
        for number, lesson_id in enumerate(dict.fromkeys(lesson_id for _, lesson_id in ideas), start=1)
    }
    lessons_text = "\n".join(
        f"- C{number}: {lesson_titles.get(lesson_id, '')}" for lesson_id, number in lesson_numbers.items()
    )
    catalog = json_lines(
        {
            "idea_id": number,
            "cours": f"C{lesson_numbers[lesson_id]}",
            "type": idea.idea_type,
            "title": idea.title,
            "summary": idea.summary,
        }
        for number, (idea, lesson_id) in enumerate(ideas, start=1)
    )
    angle_text = f"Angle de la synthèse, à suivre pour choisir les groupes: {angle}\n\n" if angle else ""
    return (
        f"{prompt.strip()}\n\n{angle_text}"
        f"Nombre de groupes: entre {group_range[0]} et {group_range[1]}.\n"
        f"Identifiants autorisés: 1 à {len(ideas)}.\n\n"
        f"Cours:\n{lessons_text}\n\n"
        f"Catalogue des idées (une par ligne):\n{catalog}"
    )


def _add_version(session: Session, version: BookletSynthesis) -> None:
    """Add the version as the current one. The booklet must be locked."""
    last_number = session.exec(
        select(func.max(BookletSynthesis.version_number)).where(
            BookletSynthesis.booklet_id == version.booklet_id
        )
    ).one()
    version.version_number = (last_number or 0) + 1
    _clear_current(session, version.booklet_id)
    version.is_current = True
    session.add(version)
    session.flush()


def _clear_current(session: Session, booklet_id: int) -> None:
    for row in session.exec(
        select(BookletSynthesis).where(
            BookletSynthesis.booklet_id == booklet_id,
            BookletSynthesis.is_current == True,  # noqa: E712
        )
    ).all():
        row.is_current = False
        session.add(row)
    session.flush()


async def group_ideas_async(
    session: Session,
    booklet_id: int,
    options: SynthesisGroupRequest,
    created_by_id: str | None = None,
) -> dict[str, Any]:
    """Group the current ideas of the booklet's lessons in a new version."""
    lesson_ids = _included_lesson_ids(session, booklet_id)
    extractions = _current_extractions(session, lesson_ids)
    extraction_ids = [extractions[lesson_id][0] for lesson_id in lesson_ids if lesson_id in extractions]
    ideas = get_ideas(session, extraction_ids)
    if not ideas:
        raise SynthesisError("No ideas have been extracted from the lessons of this booklet")
    lesson_titles = dict(session.exec(select(Lesson.id, Lesson.title).where(col(Lesson.id).in_(lesson_ids))).all())

    config = step_config("grouping")
    target_words = options.target_words or load_config()["synthesis"]["target_words"]
    if options.min_groups is not None and options.max_groups is not None:
        group_range = (options.min_groups, options.max_groups)
    else:
        group_range = suggest_group_range(target_words, len(ideas))
    llm, metadata = get_prompt_llm(session, config, "synthesis", options.use_flex)
    prompt = build_group_prompt(config["prompt"], options.angle, group_range, ideas, lesson_titles)
    # The LLM works with short numbers; the database ids are restored afterwards.
    idea_ids = {number: idea.id for number, (idea, _) in enumerate(ideas, start=1)}
    ideas_by_number = {
        number: {"item_id": number, "title": idea.title, "summary": idea.summary}
        for number, (idea, _) in enumerate(ideas, start=1)
    }
    # Do not keep a transaction open during the LLM calls.
    session.commit()

    result = await invoke_structured_with_retry(llm, GroupedIdeasResult, prompt)
    groups, missing, report = validate_groups(result, set(idea_ids))
    report["forgotten"] = len(missing)
    if missing:
        placed = await _place_missing(
            llm,
            [ideas_by_number[number] for number in missing],
            [
                {"target_id": index, "title": group.title, "summary": group.summary}
                for index, group in enumerate(groups)
            ],
            "Des idées extraites de cours de Torah n'ont pas été classées. Placez chacune dans un groupe existant.",
        )
        for number, index in placed.items():
            groups[index].idea_ids.append(number)
        missing = [number for number in missing if number not in placed]
    report["unassigned"] = len(missing)

    try:
        lock_editable_booklet(session, booklet_id)
        version = BookletSynthesis(
            booklet_id=booklet_id,
            version_number=0,
            angle=options.angle or None,
            target_words=target_words,
            extraction_ids=extraction_ids,
            generation_metadata={
                "group": {
                    **metadata,
                    "prompt": config["prompt"],
                    "group_range": list(group_range),
                    "validation": report,
                }
            },
            created_by_id=created_by_id,
        )
        _add_version(session, version)
        for position, group in enumerate(groups, start=1):
            session.add(
                SynthesisSection(
                    synthesis_id=version.id,
                    position=position,
                    title=group.title,
                    summary=group.summary,
                    idea_ids=[idea_ids[number] for number in group.idea_ids],
                )
            )
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Booklet %s: %s ideas in %s groups, validation %s", booklet_id, len(ideas), len(groups), report)
    return {
        "version_id": version.id,
        "version_number": version.version_number,
        "ideas": len(ideas),
        "groups": len(groups),
        "validation": report,
    }


# ── Step 2: plan ──────────────────────────────────────────────────────────────


def build_plan_prompt(
    prompt: str, angle: str | None, chapter_range: tuple[int, int], sections: Sequence[SynthesisSection]
) -> str:
    """Configured prompt, then the options and the groups, numbered from 1."""
    catalog = json_lines(
        {
            "group_index": number,
            "title": section.title,
            "summary": section.summary,
            "nombre_idees": len(section.idea_ids),
        }
        for number, section in enumerate(sections, start=1)
    )
    angle_text = f"Angle de la synthèse: {angle}\n\n" if angle else ""
    return (
        f"{prompt.strip()}\n\n{angle_text}"
        f"Nombre de chapitres: entre {chapter_range[0]} et {chapter_range[1]}.\n"
        f"group_index autorisés: 1 à {len(sections)}.\n\n"
        f"Groupes (un par ligne):\n{catalog}"
    )


async def plan_synthesis_async(
    session: Session,
    booklet_id: int,
    version_id: int,
    options: SynthesisPlanRequest,
    created_by_id: str | None = None,
) -> dict[str, Any]:
    """Arrange the groups of a version in chapters.

    Completes the version when it has no plan yet; otherwise creates a new version,
    so that a plan (and its manual edits) is never overwritten.
    """
    version = get_version(session, booklet_id, version_id)
    sections = ordered_sections(get_chapters(session, version_id), get_sections(session, version_id))
    if not sections:
        raise SynthesisError("This version has no group of ideas")
    config = step_config("plan")
    if options.min_chapters is not None and options.max_chapters is not None:
        chapter_range = (options.min_chapters, options.max_chapters)
    else:
        chapter_range = suggest_chapter_range(len(sections))
    llm, metadata = get_prompt_llm(session, config, "synthesis", options.use_flex)
    prompt = build_plan_prompt(config["prompt"], version.angle, chapter_range, sections)
    section_ids = {number: section.id for number, section in enumerate(sections, start=1)}
    sections_by_number = {
        number: {"item_id": number, "title": section.title, "summary": section.summary}
        for number, section in enumerate(sections, start=1)
    }
    # Do not keep a transaction open during the LLM calls.
    session.commit()

    result = await invoke_structured_with_retry(llm, PlanResult, prompt)
    chapters, missing, report = validate_plan(result, set(section_ids))
    report["forgotten"] = len(missing)
    if missing:
        placed = await _place_missing(
            llm,
            [sections_by_number[number] for number in missing],
            [
                {"target_id": index, "title": chapter.title, "summary": chapter.summary}
                for index, chapter in enumerate(chapters)
            ],
            "Des groupes d'idées manquent dans le plan d'une synthèse. Placez chacun dans un chapitre existant.",
        )
        for number, index in placed.items():
            chapters[index].group_indices.append(number)
        missing = [number for number in missing if number not in placed]
    report["unplanned"] = len(missing)

    try:
        lock_editable_booklet(session, booklet_id)
        version = get_version(session, booklet_id, version_id)
        current_sections = {section.id: section for section in get_sections(session, version_id)}
        if get_chapters(session, version_id):
            version, current_sections = copy_version(session, version, current_sections, created_by_id)
        elif not version.is_current:
            _clear_current(session, booklet_id)
            version.is_current = True
        version.title = result.title.strip() or None
        version.generation_metadata = {
            **version.generation_metadata,
            "plan": {
                **metadata,
                "prompt": config["prompt"],
                "chapter_range": list(chapter_range),
                "validation": report,
            },
        }
        _touch(version)
        session.add(version)
        for position, chapter in enumerate(chapters, start=1):
            row = SynthesisChapter(
                synthesis_id=version.id, position=position, title=chapter.title, summary=chapter.summary
            )
            session.add(row)
            session.flush()
            place_sections(
                session, [current_sections[section_ids[number]] for number in chapter.group_indices], row.id
            )
        place_sections(session, [current_sections[section_ids[number]] for number in missing], None)
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Synthesis version %s: plan in %s chapters, validation %s", version.id, len(chapters), report)
    return {
        "version_id": version.id,
        "version_number": version.version_number,
        "chapters": len(chapters),
        "validation": report,
    }


def _touch(version: BookletSynthesis) -> None:
    version.revision += 1
    version.updated_at = datetime.utcnow()


def place_sections(session: Session, sections: Sequence[SynthesisSection], chapter_id: int | None) -> None:
    for position, section in enumerate(sections, start=1):
        section.chapter_id = chapter_id
        section.position = position
        session.add(section)


def copy_version(
    session: Session,
    source: BookletSynthesis,
    sections: dict[int | None, SynthesisSection],
    created_by_id: str | None,
) -> tuple[BookletSynthesis, dict[int | None, SynthesisSection]]:
    """New current version with the same groups, no plan and no text.

    Returns it with its sections, keyed by the id of the section they were copied from.
    """
    copy = BookletSynthesis(
        booklet_id=source.booklet_id,
        version_number=0,
        angle=source.angle,
        target_words=source.target_words,
        extraction_ids=list(source.extraction_ids),
        generation_metadata={key: value for key, value in source.generation_metadata.items() if key != "write"},
        created_by_id=created_by_id,
    )
    _add_version(session, copy)
    copies: dict[int | None, SynthesisSection] = {}
    for source_id, section in sections.items():
        copies[source_id] = SynthesisSection(
            synthesis_id=copy.id,
            position=section.position,
            title=section.title,
            summary=section.summary,
            idea_ids=list(section.idea_ids),
        )
    return copy, copies


def ordered_sections(
    chapters: Sequence[SynthesisChapter], sections: Sequence[SynthesisSection]
) -> list[SynthesisSection]:
    """Sections in reading order, the ones that are not in the plan last."""
    rank = {chapter.id: index for index, chapter in enumerate(chapters)}
    return sorted(sections, key=lambda section: (rank.get(section.chapter_id, len(rank)), section.position))


# ── Tasks ─────────────────────────────────────────────────────────────────────


def _booklet_tasks(session: Session, booklet_id: int) -> list[Task]:
    """Synthesis tasks of the booklet, latest first."""
    rows = session.exec(
        select(Task).where(col(Task.task_type).in_(SYNTHESIS_TASK_TYPES)).order_by(col(Task.id).desc())
    ).all()
    return [row for row in rows if (row.parameters or {}).get("booklet_id") == booklet_id]


def ensure_no_active_step(session: Session, booklet_id: int) -> None:
    """Only one step runs at a time. The booklet must be locked."""
    if any(task.status in ACTIVE_TASK_STATUSES for task in _booklet_tasks(session, booklet_id)):
        raise SynthesisConflictError("A synthesis step is already waiting or running for this booklet")


def launch_step(
    session: Session,
    booklet_id: int,
    task_type: str,
    parameters: dict[str, Any],
    actor: dict[str, Any],
) -> Task:
    """Create the task. The booklet must be locked."""
    ensure_no_active_step(session, booklet_id)
    log_event(
        session=session,
        actor=actor,
        entity_type="booklet",
        entity_id=str(booklet_id),
        action="synthesis.generation_requested",
        payload={"task_type": task_type, **parameters},
    )
    return crud.create_task(
        session=session,
        task_type=task_type,
        parameters={**parameters, "booklet_id": booklet_id, "origin": TASK_ORIGIN_BOOKLET},
        created_by_id=actor.get("sub"),
    )


def launch_grouping(
    session: Session, booklet_id: int, options: SynthesisGroupRequest, actor: dict[str, Any]
) -> Task:
    lock_editable_booklet(session, booklet_id)
    if not _included_lesson_ids(session, booklet_id):
        raise SynthesisError("This booklet has no included lesson")
    return launch_step(session, booklet_id, GROUP_TASK_TYPE, options.model_dump(), actor)


def launch_plan(
    session: Session, booklet_id: int, version_id: int, options: SynthesisPlanRequest, actor: dict[str, Any]
) -> Task:
    lock_editable_booklet(session, booklet_id)
    get_version(session, booklet_id, version_id)
    return launch_step(
        session, booklet_id, PLAN_TASK_TYPE, {**options.model_dump(), "version_id": version_id}, actor
    )


def run_synthesis_task(
    session: Session, task_type: str, parameters: dict[str, Any], created_by_id: str | None = None
) -> dict[str, Any]:
    """Run a grouping or plan task (worker)."""
    booklet_id = parameters["booklet_id"]
    if task_type == GROUP_TASK_TYPE:
        return asyncio.run(
            group_ideas_async(
                session, booklet_id, SynthesisGroupRequest.model_validate(parameters), created_by_id
            )
        )
    if task_type == PLAN_TASK_TYPE:
        return asyncio.run(
            plan_synthesis_async(
                session,
                booklet_id,
                parameters["version_id"],
                SynthesisPlanRequest.model_validate(parameters),
                created_by_id,
            )
        )
    raise SynthesisError(f"Unknown synthesis step: {task_type}")


# ── Reading ───────────────────────────────────────────────────────────────────


def _lesson_statuses(
    session: Session, lesson_ids: Sequence[int], extractions: dict[int, tuple[int, str]]
) -> list[SynthesisLessonStatus]:
    extraction_ids = [extraction_id for extraction_id, _ in extractions.values()]
    counts = dict(
        session.exec(
            select(LessonIdea.extraction_id, func.count(col(LessonIdea.id)))
            .where(col(LessonIdea.extraction_id).in_(extraction_ids))
            .group_by(col(LessonIdea.extraction_id))
        ).all()
    )
    in_progress = {
        (task.parameters or {}).get("lesson_id")
        for task in session.exec(
            select(Task).where(
                Task.task_type == IDEAS_TASK_TYPE, col(Task.status).in_(ACTIVE_TASK_STATUSES)
            )
        ).all()
    }
    # Only the needed columns: transcripts are large.
    rows = {
        row[0]: row
        for row in session.exec(
            select(Lesson.id, Lesson.title, Lesson.status, Lesson.edited_transcript).where(
                col(Lesson.id).in_(lesson_ids)
            )
        ).all()
    }
    statuses: list[SynthesisLessonStatus] = []
    for lesson_id in lesson_ids:
        if lesson_id not in rows:
            continue
        _, title, status, edited_transcript = rows[lesson_id]
        paragraphs = build_paragraphs(edited_transcript_markdown(edited_transcript))
        extraction_id, source_hash = extractions.get(lesson_id, (None, None))
        if lesson_id in in_progress:
            state = "in_progress"
        elif extraction_id is None:
            state = "missing"
        elif compute_source_hash(paragraphs) != source_hash:
            state = "outdated"
        else:
            state = "ready"
        statuses.append(
            SynthesisLessonStatus(
                lesson_id=lesson_id,
                hashid=encode_id(lesson_id),
                title=title,
                is_validated=status == "validated",
                has_edited_text=bool(paragraphs),
                ideas_state=state,
                ideas_count=counts.get(extraction_id, 0),
            )
        )
    return statuses


def _count_by_version(
    session: Session, column: Any, version_ids: Sequence[int], *conditions: Any
) -> dict[int, int]:
    return dict(
        session.exec(
            select(column, func.count()).where(column.in_(version_ids), *conditions).group_by(column)
        ).all()
    )


def get_overview(session: Session, booklet_id: int) -> BookletSynthesisOverview:
    """State of the lessons, versions and latest task of a booklet."""
    _get_booklet(session, booklet_id)
    lesson_ids = _included_lesson_ids(session, booklet_id)
    extractions = _current_extractions(session, lesson_ids)
    current_ids = {extraction_id for extraction_id, _ in extractions.values()}
    versions = session.exec(
        select(BookletSynthesis)
        .where(BookletSynthesis.booklet_id == booklet_id)
        .order_by(col(BookletSynthesis.version_number).desc())
    ).all()
    version_ids = [version.id for version in versions]
    chapters_count = _count_by_version(session, col(SynthesisChapter.synthesis_id), version_ids)
    sections_count = _count_by_version(session, col(SynthesisSection.synthesis_id), version_ids)
    written_count = _count_by_version(
        session,
        col(SynthesisSection.synthesis_id),
        version_ids,
        col(SynthesisSection.chapter_id).is_not(None),
        col(SynthesisSection.content) != "",
    )
    task = next(iter(_booklet_tasks(session, booklet_id)), None)
    return BookletSynthesisOverview(
        lessons=_lesson_statuses(session, lesson_ids, extractions),
        default_target_words=load_config()["synthesis"]["target_words"],
        versions=[
            SynthesisVersionSummary(
                id=version.id,
                version_number=version.version_number,
                is_current=version.is_current,
                title=version.title,
                angle=version.angle,
                target_words=version.target_words,
                chapters_count=chapters_count.get(version.id, 0),
                sections_count=sections_count.get(version.id, 0),
                written_sections_count=written_count.get(version.id, 0),
                is_outdated=set(version.extraction_ids) != current_ids,
                created_at=version.created_at,
            )
            for version in versions
        ],
        task=SynthesisTaskStatus.model_validate(task, from_attributes=True) if task else None,
    )


def _section_response(section: SynthesisSection, known_ideas: set[int | None]) -> SynthesisSectionResponse:
    return SynthesisSectionResponse(
        id=section.id,
        title=section.title,
        summary=section.summary,
        # Ideas disappear with their lesson when it is deleted.
        idea_ids=[idea_id for idea_id in section.idea_ids if idea_id in known_ideas],
        content=section.content,
        content_revision=section.content_revision,
        is_edited=section.is_edited,
        content_report=section.content_report,
    )


def get_version_detail(session: Session, booklet_id: int, version_id: int) -> SynthesisVersionResponse:
    """Plan, groups, ideas and text of a version."""
    version = get_version(session, booklet_id, version_id)
    chapters = get_chapters(session, version_id)
    sections = get_sections(session, version_id)
    ideas = get_ideas(session, version.extraction_ids)
    known_ideas = {idea.id for idea, _ in ideas}
    assigned = {idea_id for section in sections for idea_id in section.idea_ids}
    lesson_ids = list(dict.fromkeys(lesson_id for _, lesson_id in ideas))
    titles = dict(session.exec(select(Lesson.id, Lesson.title).where(col(Lesson.id).in_(lesson_ids))).all())
    texts = [version.title or ""]
    for row in (*chapters, *sections, *(idea for idea, _ in ideas)):
        texts += [row.title, row.summary]
    contents = [section.content for section in ordered_sections(chapters, sections)]
    citations = build_citations(session, contents)
    texts += [*contents, *(citation.text or "" for citation in citations)]
    return SynthesisVersionResponse(
        id=version.id,
        version_number=version.version_number,
        is_current=version.is_current,
        revision=version.revision,
        title=version.title,
        angle=version.angle,
        target_words=version.target_words,
        chapters=[
            SynthesisChapterResponse(
                id=chapter.id,
                title=chapter.title,
                summary=chapter.summary,
                sections=[
                    _section_response(section, known_ideas)
                    for section in sections
                    if section.chapter_id == chapter.id
                ],
            )
            for chapter in chapters
        ],
        unplanned_sections=[
            _section_response(section, known_ideas) for section in sections if section.chapter_id is None
        ],
        ideas=[
            SynthesisIdeaResponse(
                id=idea.id,
                lesson_id=lesson_id,
                title=idea.title,
                idea_type=idea.idea_type,
                summary=idea.summary,
            )
            for idea, lesson_id in ideas
        ],
        unassigned_idea_ids=[idea.id for idea, _ in ideas if idea.id not in assigned],
        lessons=[
            SynthesisLessonReference(
                id=lesson_id, hashid=encode_id(lesson_id), title=titles.get(lesson_id) or ""
            )
            for lesson_id in lesson_ids
        ],
        citations=citations,
        hebrew_terms=find_hebrew_terms(session, texts),
    )


# ── Manual edits ──────────────────────────────────────────────────────────────


def update_plan(
    session: Session, booklet_id: int, version_id: int, data: SynthesisPlanUpdate, actor: dict[str, Any]
) -> SynthesisVersionResponse:
    """Replace the title, chapters and order of the sections of a version."""
    lock_editable_booklet(session, booklet_id)
    version = get_version(session, booklet_id, version_id)
    if version.revision != data.revision:
        raise SynthesisConflictError("This synthesis was changed in the meantime: reload it")
    sections = {section.id: section for section in get_sections(session, version_id)}
    chapters = {chapter.id: chapter for chapter in get_chapters(session, version_id)}
    placed = [s.id for chapter in data.chapters for s in chapter.sections]
    placed += [s.id for s in data.unplanned_sections]
    if sorted(placed) != sorted(sections):
        raise SynthesisError("Every section of the synthesis must appear exactly once")
    kept = [chapter.id for chapter in data.chapters if chapter.id is not None]
    if len(set(kept)) != len(kept) or not set(kept) <= set(chapters):
        raise SynthesisError("Unknown or repeated chapter")

    def place(updates: Sequence[SynthesisSectionUpdate], chapter_id: int | None) -> None:
        rows = [sections[update.id] for update in updates]
        for row, update in zip(rows, updates, strict=True):
            row.title = update.title
            row.summary = update.summary
        place_sections(session, rows, chapter_id)

    for position, update in enumerate(data.chapters, start=1):
        chapter = chapters[update.id] if update.id is not None else SynthesisChapter(synthesis_id=version_id)
        chapter.position = position
        chapter.title = update.title
        chapter.summary = update.summary
        session.add(chapter)
        session.flush()
        place(update.sections, chapter.id)
    place(data.unplanned_sections, None)
    session.flush()
    for chapter_id, chapter in chapters.items():
        if chapter_id not in kept:
            session.delete(chapter)
    version.title = data.title or None
    _touch(version)
    session.add(version)
    log_event(
        session=session,
        actor=actor,
        entity_type="booklet",
        entity_id=str(booklet_id),
        action="synthesis.plan_updated",
        payload={"version_id": version_id, "version_number": version.version_number},
    )
    session.commit()
    return get_version_detail(session, booklet_id, version_id)


def make_version_current(session: Session, booklet_id: int, version_id: int, actor: dict[str, Any]) -> None:
    """Make an older version the current one again."""
    lock_editable_booklet(session, booklet_id)
    version = get_version(session, booklet_id, version_id)
    if version.is_current:
        return
    _clear_current(session, booklet_id)
    version.is_current = True
    session.add(version)
    log_event(
        session=session,
        actor=actor,
        entity_type="booklet",
        entity_id=str(booklet_id),
        action="synthesis.version_restored",
        payload={"version_id": version_id, "version_number": version.version_number},
    )
    session.commit()

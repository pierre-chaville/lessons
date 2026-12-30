"""Extraction of the ideas of a lesson from its edited text.

One structured LLM call per lesson, configured in ``config.ideas`` (idea types
and prompts). The output is checked in code before it is saved: paragraph ids,
idea types, parts, and presence of the verbatim in the cited paragraphs.
"""

import asyncio
from difflib import SequenceMatcher
import logging
import re
from typing import Any
import unicodedata

from sqlmodel import Session, select

from app import crud
from app.config import load_config
from app.models import Lesson, LessonIdea, LessonIdeaExtraction
from app.schemas.common import HebrewMode, parse_hebrew_mode
from app.schemas.lesson_idea import (
    LessonExtraction,
    LessonIdeaParagraph,
    LessonIdeaPart,
    LessonIdeaResponse,
    LessonIdeasResponse,
)
from app.services.shared.edited_transcript import (
    compute_markdown_hash,
    edited_transcript_markdown,
    markdown_to_paragraph_rows,
)
from app.services.shared.llm_utils import get_prompt_llm, invoke_structured_with_retry

logger = logging.getLogger(__name__)

IDEAS_TASK_TYPE = "ideas"
# Share of the words of a verbatim that must be found, in order, in the cited paragraphs.
VERBATIM_MIN_WORD_RATIO = 0.85
HEBREW_LETTER_RE = re.compile(r"[\u05d0-\u05ea]")


class IdeaExtractionError(Exception):
    """The ideas of a lesson cannot be extracted (missing input or unusable output)."""


def build_paragraphs(markdown: str) -> list[dict[str, Any]]:
    """Numbered copy of the edited text. ``index`` matches ``markdown_to_paragraphs``."""
    return [
        {"id": f"P{index + 1:03d}", "index": index, "text": text, "is_heading": is_heading}
        for index, (text, is_heading) in enumerate(markdown_to_paragraph_rows(markdown))
    ]


def compute_source_hash(paragraphs: list[dict[str, Any]]) -> str:
    return compute_markdown_hash("\n\n".join(paragraph["text"] for paragraph in paragraphs))


def build_extraction_prompt(
    prompt: str, idea_types: list[dict[str, str]], paragraphs: list[dict[str, Any]]
) -> str:
    """Configured prompt, then the idea types and the paragraphs.

    Headings are given without id: they are context and cannot be cited.
    """
    types_text = "\n".join(
        f"- {item['name']}: {item['description']} (summary: {item['summary_size']})"
        for item in idea_types
    )
    paragraphs_text = "\n\n".join(
        f"## {paragraph['text']}" if paragraph["is_heading"] else f"[{paragraph['id']}] {paragraph['text']}"
        for paragraph in paragraphs
    )
    return (
        f"{prompt.strip()}\n\n"
        "Liste des idea_types autorisés (avec consigne de longueur de summary):\n"
        f"{types_text}\n\n"
        "Texte du cours découpé en paragraphes avec identifiants:\n\n"
        f"{paragraphs_text}"
    )


def _words(text: str) -> list[str]:
    """Lowercase words without accents, niqqud, punctuation and markdown."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", stripped.casefold())


def is_verbatim_found(verbatim: str, text: str) -> bool:
    """Whether the quote is in the text, allowing small differences and "[...]" cuts."""
    text_words = _words(text)
    fragments = [words for part in re.split(r"\.\.\.|…", verbatim) if (words := _words(part))]
    if not fragments:
        return False
    for words in fragments:
        size = len(words)
        if any(text_words[i:i + size] == words for i in range(len(text_words) - size + 1)):
            continue
        # Compare with the passage around the longest common sequence only: words
        # scattered over the whole text are not a quote.
        longest = SequenceMatcher(None, text_words, words, autojunk=False).find_longest_match()
        margin = 1 + size // 10
        start = max(0, longest.a - longest.b - margin)
        window = text_words[start:longest.a - longest.b + size + margin]
        blocks = SequenceMatcher(None, window, words, autojunk=False).get_matching_blocks()
        if sum(block.size for block in blocks) < VERBATIM_MIN_WORD_RATIO * size:
            return False
    return True


def _normalize_paragraph_id(raw: str) -> str | None:
    match = re.search(r"\d+", raw)
    return f"P{int(match.group()):03d}" if match else None


def validate_ideas(
    extraction: LessonExtraction,
    paragraphs: list[dict[str, Any]],
    idea_types: list[dict[str, str]],
) -> tuple[list[LessonIdeaPart], list[LessonIdea], dict[str, int]]:
    """Parts and ideas that are safe to save, with a report of what was fixed."""
    citable = {p["id"]: p["text"] for p in paragraphs if not p["is_heading"]}
    types_by_key = {" ".join(_words(item["name"].replace("_", " "))): item["name"] for item in idea_types}
    report = {
        "dropped_ideas": 0,
        "unknown_paragraph_ids": 0,
        "unknown_types": 0,
        "unknown_parts": 0,
        "verbatims_not_found": 0,
    }

    parts: list[LessonIdeaPart] = []
    for part in extraction.parts:
        if part.title.strip() and all(part.part_index != known.part_index for known in parts):
            parts.append(LessonIdeaPart(part_index=part.part_index, title=part.title.strip()))
    if not parts:
        raise IdeaExtractionError("The LLM returned no lesson part")
    part_indexes = {part.part_index for part in parts}

    ideas: list[LessonIdea] = []
    for raw in extraction.ideas:
        paragraph_ids: list[str] = []
        for raw_id in raw.paragraph_ids:
            paragraph_id = _normalize_paragraph_id(raw_id)
            if paragraph_id not in citable:
                report["unknown_paragraph_ids"] += 1
            elif paragraph_id not in paragraph_ids:
                paragraph_ids.append(paragraph_id)
        if not paragraph_ids or not raw.title.strip() or not raw.summary.strip():
            report["dropped_ideas"] += 1
            continue
        paragraph_ids.sort(key=lambda value: int(value[1:]))

        idea_type = types_by_key.get(" ".join(_words(raw.idea_type.replace("_", " "))))
        if idea_type is None:
            report["unknown_types"] += 1

        part_index = raw.part_index
        if part_index not in part_indexes:
            report["unknown_parts"] += 1
            part_index = ideas[-1].part_index if ideas else parts[0].part_index

        verbatim = raw.representative_verbatim.strip()
        verbatim_found = is_verbatim_found(
            verbatim, "\n".join(citable[paragraph_id] for paragraph_id in paragraph_ids)
        )
        if not verbatim_found:
            report["verbatims_not_found"] += 1

        ideas.append(
            LessonIdea(
                position=len(ideas) + 1,
                part_index=part_index,
                title=raw.title.strip(),
                idea_type=idea_type,
                summary=raw.summary.strip(),
                paragraph_ids=paragraph_ids,
                verbatim=verbatim,
                verbatim_found=verbatim_found,
            )
        )
    if not ideas:
        raise IdeaExtractionError("The LLM returned no usable idea")
    return parts, ideas, report


def _select_prompt(ideas_config: dict[str, Any], prompt_type: str | None) -> dict[str, Any]:
    prompts = ideas_config.get("prompts") or []
    selected = next((p for p in prompts if prompt_type and p.get("name") == prompt_type), None)
    if selected is None and prompts:
        selected = prompts[0]
    if selected is None or not (selected.get("text") or "").strip():
        raise IdeaExtractionError("No idea extraction prompt configured in config.ideas")
    return selected


async def extract_lesson_ideas_async(
    session: Session,
    lesson_id: int,
    prompt_type: str | None = None,
    use_flex: bool = False,
) -> dict[str, Any]:
    """Extract the ideas of a lesson and make them its current ideas.

    Raises when nothing could be saved; the previous ideas are then kept.
    """
    lesson = crud.get_lesson(session, lesson_id)
    if lesson is None:
        raise IdeaExtractionError(f"Lesson {lesson_id} not found")
    paragraphs = build_paragraphs(edited_transcript_markdown(lesson.edited_transcript))
    if all(paragraph["is_heading"] for paragraph in paragraphs):
        raise IdeaExtractionError("The lesson has no edited text to extract ideas from")
    # Read with the text: the lesson may be edited during the LLM call.
    hebrew_mode = parse_hebrew_mode(lesson.edited_transcript_hebrew_mode).value

    ideas_config = load_config().get("ideas") or {}
    idea_types = ideas_config.get("idea_types") or []
    if not idea_types:
        raise IdeaExtractionError("No idea type configured in config.ideas")
    prompt = _select_prompt(ideas_config, prompt_type)

    llm, llm_metadata = get_prompt_llm(session, prompt, IDEAS_TASK_TYPE, use_flex)
    metadata = {
        "prompt_name": prompt.get("name"),
        "prompt": prompt["text"],
        "idea_types": idea_types,
        **llm_metadata,
    }
    # Do not keep a transaction open during the LLM call.
    session.commit()

    extraction = await invoke_structured_with_retry(
        llm, LessonExtraction, build_extraction_prompt(prompt["text"], idea_types, paragraphs)
    )
    parts, ideas, report = validate_ideas(extraction, paragraphs, idea_types)

    try:
        # The lesson and booklet queues may process the same lesson at once.
        session.exec(select(Lesson.id).where(Lesson.id == lesson_id).with_for_update()).first()
        for previous in session.exec(
            select(LessonIdeaExtraction).where(
                LessonIdeaExtraction.lesson_id == lesson_id,
                LessonIdeaExtraction.is_current == True,  # noqa: E712
            )
        ).all():
            previous.is_current = False
            session.add(previous)
        session.flush()
        row = LessonIdeaExtraction(
            lesson_id=lesson_id,
            is_current=True,
            paragraphs=paragraphs,
            source_hash=compute_source_hash(paragraphs),
            central_question=(extraction.question_centrale or "").strip() or None,
            main_thread=extraction.fil_conducteur.strip(),
            parts=[part.model_dump() for part in parts],
            hebrew_mode=hebrew_mode,
            extraction_metadata={**metadata, "validation": report},
        )
        session.add(row)
        session.flush()
        for idea in ideas:
            idea.extraction_id = row.id
            session.add(idea)
        session.commit()
    except Exception:
        session.rollback()
        raise

    logger.info("Lesson %s: %s ideas extracted, validation %s", lesson_id, len(ideas), report)
    return {"ideas": len(ideas), "parts": len(parts), "validation": report}


def extract_lesson_ideas(
    session: Session,
    lesson_id: int,
    prompt_type: str | None = None,
    use_flex: bool = False,
) -> dict[str, Any]:
    """Synchronous wrapper for extract_lesson_ideas_async (worker)."""
    return asyncio.run(
        extract_lesson_ideas_async(
            session=session, lesson_id=lesson_id, prompt_type=prompt_type, use_flex=use_flex
        )
    )


def _generated_texts(ideas: LessonIdeasResponse) -> list[str]:
    """Texts written by the LLM, without the paragraphs of the lesson."""
    return [
        ideas.central_question or "",
        ideas.main_thread,
        *(part.title for part in ideas.parts),
        *(text for idea in ideas.ideas for text in (idea.title, idea.summary, idea.verbatim)),
    ]


def get_hebrew_idea_texts(session: Session, lesson: Lesson) -> list[str]:
    """Texts of the current ideas (and their paragraphs) whose Hebrew terms can be displayed."""
    ideas = get_lesson_ideas(session, lesson)
    texts: list[str] = []
    if ideas and ideas.hebrew_mode != HebrewMode.TRANSLIT:
        texts.extend(_generated_texts(ideas))
    if ideas and ideas.paragraphs_hebrew_mode != HebrewMode.TRANSLIT:
        texts.extend(paragraph.text for paragraph in ideas.paragraphs)
    return texts


def get_lesson_ideas(session: Session, lesson: Lesson) -> LessonIdeasResponse | None:
    """Current ideas of a lesson, or None when they were never extracted."""
    row = session.exec(
        select(LessonIdeaExtraction).where(
            LessonIdeaExtraction.lesson_id == lesson.id,
            LessonIdeaExtraction.is_current == True,  # noqa: E712
        )
    ).first()
    if row is None:
        return None
    ideas = session.exec(
        select(LessonIdea).where(LessonIdea.extraction_id == row.id).order_by(LessonIdea.position)
    ).all()
    current = build_paragraphs(edited_transcript_markdown(lesson.edited_transcript))
    source_mode = parse_hebrew_mode(row.hebrew_mode)
    response = LessonIdeasResponse(
        id=row.id,
        created_at=row.created_at,
        is_outdated=compute_source_hash(current) != row.source_hash,
        hebrew_mode=source_mode,
        paragraphs_hebrew_mode=source_mode,
        central_question=row.central_question,
        main_thread=row.main_thread,
        parts=[LessonIdeaPart(**part) for part in row.parts],
        ideas=[LessonIdeaResponse(**idea.model_dump(exclude={"extraction_id"})) for idea in ideas],
        paragraphs=[LessonIdeaParagraph(**paragraph) for paragraph in row.paragraphs],
    )
    # The prompt may ask for the Hebrew alphabet even when the edited text is transliterated.
    if source_mode == HebrewMode.TRANSLIT and any(
        HEBREW_LETTER_RE.search(text) for text in _generated_texts(response)
    ):
        response.hebrew_mode = HebrewMode.NATIVE
    return response

"""Citations in the text of a synthesis.

A text cites a lesson paragraph with ``[E12:P003]``: paragraph P003 of the idea
extraction 12, whose copy of the lesson text never changes. The numbers shown to
the user are computed on reading, so they always follow the order of the plan.
"""

from collections.abc import Iterable, Mapping, Sequence
import re
from typing import NamedTuple

from sqlmodel import Session, col, select

from app.models import Lesson, LessonIdeaExtraction
from app.schemas.synthesis import SynthesisCitation

_REFERENCE = re.compile(r"(?:E(\d+)\s*:\s*)?P(\d+)", re.IGNORECASE)
# One bracket holding one or several references, e.g. "[E12:P003, P004; E15:P001]".
_CITATION = re.compile(
    r"([ \t]*)\\?[\[(]\s*"
    r"(E\d+\s*:\s*P\d+(?:(?:\s*(?:[,;–-]|et|and)\s*|\s+)(?:E\d+\s*:\s*)?P\d+)*)"
    r"\s*\\?[\])]",
    re.IGNORECASE,
)
_STORED_CITATION = re.compile(r"\[(E(\d+):P\d+)\]")


class CitableParagraph(NamedTuple):
    reference: str
    lesson_id: int
    text: str


def make_reference(extraction_id: int, paragraph_id: str) -> str:
    return f"E{extraction_id}:{paragraph_id}"


def normalize_citations(content: str, allowed: Iterable[str]) -> tuple[str, int]:
    """Text with every citation written ``[E12:P003]``, and the number of references removed."""
    allowed = set(allowed)
    unknown = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal unknown
        references: list[str] = []
        extraction_id = ""
        for found in _REFERENCE.finditer(match[2]):
            # "E12:P003, P004": the second paragraph is in the same extraction.
            extraction_id = found[1] or extraction_id
            reference = make_reference(int(extraction_id), f"P{int(found[2]):03d}")
            if reference not in allowed:
                unknown += 1
            elif reference not in references:
                references.append(reference)
        return match[1] + "".join(f"[{reference}]" for reference in references) if references else ""

    return _CITATION.sub(replace, content), unknown


def number_citations(content: str, numbers: Mapping[str, int]) -> str:
    """Text with ``[1]`` instead of ``[E12:P003]``."""
    return _STORED_CITATION.sub(lambda match: f"[{numbers[match[1]]}]" if match[1] in numbers else "", content)


def count_uncited_paragraphs(content: str) -> int:
    """Number of paragraphs, headings excluded, without any citation."""
    blocks = (block.strip() for block in re.split(r"\n\s*\n", content))
    return sum(1 for block in blocks if block and not block.startswith("#") and not _STORED_CITATION.search(block))


def load_citable_paragraphs(session: Session, extraction_ids: Sequence[int]) -> dict[str, CitableParagraph]:
    """Paragraphs of the extractions by reference, without the ones of deleted lessons."""
    rows = session.exec(
        select(LessonIdeaExtraction.id, LessonIdeaExtraction.lesson_id, LessonIdeaExtraction.paragraphs)
        .join(Lesson, Lesson.id == LessonIdeaExtraction.lesson_id)
        .where(col(LessonIdeaExtraction.id).in_(extraction_ids), col(Lesson.deleted_at).is_(None))
    ).all()
    rank = {extraction_id: index for index, extraction_id in enumerate(extraction_ids)}
    paragraphs: dict[str, CitableParagraph] = {}
    for extraction_id, lesson_id, items in sorted(rows, key=lambda row: rank[row[0]]):
        for item in items:
            if not item["is_heading"]:
                reference = make_reference(extraction_id, item["id"])
                paragraphs[reference] = CitableParagraph(reference, lesson_id, item["text"])
    return paragraphs


def build_citations(session: Session, contents: Iterable[str]) -> list[SynthesisCitation]:
    """Cited paragraphs, numbered in the order of their first citation in the texts."""
    extraction_ids: dict[str, int] = {}
    for content in contents:
        for match in _STORED_CITATION.finditer(content):
            extraction_ids.setdefault(match[1], int(match[2]))
    if not extraction_ids:
        return []
    paragraphs = load_citable_paragraphs(session, list(dict.fromkeys(extraction_ids.values())))
    citations: list[SynthesisCitation] = []
    for number, reference in enumerate(extraction_ids, start=1):
        paragraph = paragraphs.get(reference)
        citations.append(
            SynthesisCitation(
                reference=reference,
                number=number,
                lesson_id=paragraph.lesson_id if paragraph else None,
                text=paragraph.text if paragraph else None,
            )
        )
    return citations

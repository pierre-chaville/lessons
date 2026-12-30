"""Export of a synthesis to Markdown, Word or PDF, with numbered endnotes."""

import re
from typing import Literal

from sqlmodel import Session

from app.schemas.synthesis import PublishedSynthesis, SynthesisCitation
from app.schemas.user_preference import HebrewDisplaySettings
from app.services.exports import ExportFormat, render_hebrew_for_export, render_markdown_to_format
from app.services.synthesis.planning import SynthesisError
from app.services.synthesis.citations import number_citations

_LABELS = {
    "fr": {"contents": "Table des matières", "sources": "Sources", "unavailable": "Session supprimée"},
    "en": {"contents": "Table of contents", "sources": "Sources", "unavailable": "Deleted lesson"},
}
_HEADING = re.compile(r"^ {0,3}#{1,6}\s+", re.MULTILINE)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _endnote(citation: SynthesisCitation, titles: dict[int, str], unavailable: str, with_text: bool) -> str:
    title = titles.get(citation.lesson_id) if citation.lesson_id is not None else None
    # "E12:P003": the third paragraph of the edited version.
    paragraph = int(citation.reference.rpartition("P")[2])
    note = f"[{citation.number}] {_one_line(title)}, § {paragraph}" if title else f"[{citation.number}] {unavailable}"
    if with_text and citation.text:
        note += f"\n\n> {_one_line(citation.text)}"
    return note


def build_synthesis_markdown(
    document: PublishedSynthesis,
    *,
    language: Literal["fr", "en"],
    include_table_of_contents: bool,
    include_cited_paragraphs: bool,
) -> str:
    """Title, chapters (##), sections (###), then one endnote per citation.

    ``bench/synthesis.py`` reads this format: keep both in step.
    """
    labels = _LABELS[language]
    numbers = {citation.reference: citation.number for citation in document.citations}
    blocks = [f"# {_one_line(document.title)}"]
    if include_table_of_contents:
        lines: list[str] = []
        for number, chapter in enumerate(document.chapters, start=1):
            lines.append(f"{number}. {_one_line(chapter.title)}")
            lines += [f"   - {_one_line(section.title)}" for section in chapter.sections]
        blocks += [f"## {labels['contents']}", "\n".join(lines), "---"]
    for number, chapter in enumerate(document.chapters, start=1):
        blocks.append(f"## {number}. {_one_line(chapter.title)}")
        for section in chapter.sections:
            # Headings written inside a section stay below its title.
            content = _HEADING.sub("#### ", number_citations(section.content, numbers))
            blocks += [f"### {_one_line(section.title)}", content.strip()]
    if document.citations:
        titles = {lesson.id: lesson.title for lesson in document.lessons}
        blocks += ["---", f"## {labels['sources']}"]
        blocks += [
            _endnote(citation, titles, labels["unavailable"], include_cited_paragraphs)
            for citation in document.citations
        ]
    return "\n\n".join(blocks) + "\n"


def export_synthesis(
    session: Session,
    document: PublishedSynthesis,
    export_format: ExportFormat,
    *,
    language: str | None = None,
    include_table_of_contents: bool = True,
    include_cited_paragraphs: bool = False,
    hebrew_display: HebrewDisplaySettings | None = None,
) -> tuple[bytes, str, str]:
    """File content, file name and media type. Without ``hebrew_display`` the text stays as stored."""
    if not document.chapters:
        raise SynthesisError("This synthesis has no text to export")
    markdown = build_synthesis_markdown(
        document,
        language="fr" if (language or "").lower().startswith("fr") else "en",
        include_table_of_contents=include_table_of_contents,
        include_cited_paragraphs=include_cited_paragraphs,
    )
    if hebrew_display is not None:
        markdown = render_hebrew_for_export(session, markdown, hebrew_display)
    # ASCII name: titles can contain letters that are not allowed in HTTP headers.
    return render_markdown_to_format(markdown, f"synthesis_{document.booklet_id}", export_format)

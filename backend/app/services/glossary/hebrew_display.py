"""Render the Hebrew terms of a lesson text in a chosen Hebrew display mode (exports).

Python port of the frontend renderer (``frontend/src/utils/hebrewText.ts``,
``renderHebrewTerms``, plus the "first occurrence only" rule applied by
``HebrewTermsLayer.vue``), producing plain markdown instead of HTML: each
glossary term becomes its primary form, followed by `` (supplementary form)``
when one is chosen. Keep both implementations in step.

Pure computation: the glossary entries are loaded by the caller.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable

from app.utils.hebrew_text import hebrew_consonants, normalize_hebrew
from app.schemas.user_preference import HebrewDisplaySettings

_LETTER = "\u05d0-\u05ea"
_POINTS = "\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7"
# From the first to the last Hebrew letter (with its points), plus an optional closing geresh.
_HEBREW_SPAN_RE = re.compile(f"[{_LETTER}](?:.*[{_LETTER}])?[{_POINTS}]*['\u2019\u05f3]?", re.DOTALL)
_ALL_POINTS_RE = re.compile(f"[{_POINTS}]")
# HTML tags (doubt tags, source markers...) and link targets are never part of a term.
_MASKED_RE = re.compile(r"""<(?:[^>"']|"[^"]*"|'[^']*')*>|\]\([^)]*\)""")
_WORD_RE = re.compile(r"\S+")
_PARAGRAPH_BREAK_RE = re.compile(r"\n\s*\n")
# Punctuation allowed between the words of a multi-word term (quotations).
_INNER_PUNCTUATION_RE = re.compile("[,;:.?!\u05c3\"'\u2019\u201c\u201d\u05f3\u05f4]*")
_WHITESPACE_GAP_RE = re.compile(r"\s+")
_MAX_TERM_WORDS = 40
# Skipped when looking back for a sentence start.
_SENTENCE_LEAD = set(" \t*_>#+`«\"\u201c(-")
_SENTENCE_END = set(".!?\u2026:")
_TAG_GAP = "<tag>"


@dataclass(frozen=True)
class HebrewTerm:
    """Display data of a glossary entry (mirrors schemas.glossary.LessonHebrewTerm)."""

    id: int
    hebrew: str
    hebrew_norm: str
    hebrew_cons: str
    translit: str | None = None
    type: str | None = None
    display_mode: str | None = None
    translation: str | None = None
    validated: bool = False


@dataclass
class HebrewTermIndex:
    by_norm: dict[str, HebrewTerm] = field(default_factory=dict)
    by_consonants: dict[str, HebrewTerm] = field(default_factory=dict)


def build_hebrew_term_index(terms: Iterable[HebrewTerm]) -> HebrewTermIndex:
    """Lookup maps; on a key shared by several entries, a validated entry wins."""
    index = HebrewTermIndex()

    def put(mapping: dict[str, HebrewTerm], key: str, term: HebrewTerm) -> None:
        existing = mapping.get(key)
        if existing is None or (not existing.validated and term.validated):
            mapping[key] = term

    for term in terms:
        put(index.by_norm, term.hebrew_norm, term)
        put(index.by_consonants, term.hebrew_cons, term)
    return index


def strip_hebrew_points(text: str) -> str:
    """Hebrew text without niqqud nor cantillation (display form for fluent readers)."""
    return _ALL_POINTS_RE.sub("", unicodedata.normalize("NFC", text or ""))


@dataclass
class _Token:
    start: int
    end: int
    span: str
    prefix: str
    suffix: str
    gap_before: str


def _find_hebrew_runs(text: str) -> list[list[_Token]]:
    """Runs of consecutive Hebrew words of a paragraph (positions in the original text)."""
    masked = _MASKED_RE.sub(lambda match: " " * len(match.group(0)), text)
    runs: list[list[_Token]] = []
    current: list[_Token] = []
    previous_end = 0
    for word in _WORD_RE.finditer(masked):
        word_start = word.start()
        gap = masked[previous_end:word_start]
        original_gap = text[previous_end:word_start]
        previous_end = word.end()
        match = _HEBREW_SPAN_RE.search(word.group(0))
        if not match or _PARAGRAPH_BREAK_RE.search(gap):
            if current:
                runs.append(current)
            current = []
        if not match:
            continue
        start = word_start + match.start()
        current.append(
            _Token(
                start=start,
                end=start + len(match.group(0)),
                span=match.group(0),
                prefix=word.group(0)[: match.start()],
                suffix=word.group(0)[match.end():],
                # A masked tag in the gap is not plain whitespace: the words cannot be joined.
                gap_before=gap if original_gap == gap else _TAG_GAP,
            )
        )
    if current:
        runs.append(current)
    return runs


def _joinable(a: _Token, b: _Token) -> bool:
    """Consecutive words ``a`` and ``b`` can belong to the same term."""
    return (
        bool(_INNER_PUNCTUATION_RE.fullmatch(a.suffix))
        and bool(_INNER_PUNCTUATION_RE.fullmatch(b.prefix))
        and bool(_WHITESPACE_GAP_RE.fullmatch(b.gap_before))
    )


def _lookup(index: HebrewTermIndex, expression: str) -> HebrewTerm | None:
    return index.by_norm.get(normalize_hebrew(expression)) or index.by_consonants.get(
        hebrew_consonants(expression)
    )


def _match_run(run: list[_Token], index: HebrewTermIndex) -> list[tuple[int, int, HebrewTerm | None]]:
    """Longest glossary match first, left to right; unmatched words are returned one by one."""
    matches: list[tuple[int, int, HebrewTerm | None]] = []
    i = 0
    while i < len(run):
        max_end = i + 1
        while max_end < min(len(run), i + _MAX_TERM_WORDS) and _joinable(run[max_end - 1], run[max_end]):
            max_end += 1
        found: tuple[int, int, HebrewTerm | None] | None = None
        for j in range(max_end, i, -1):
            term = _lookup(index, " ".join(token.span for token in run[i:j]))
            if term:
                found = (run[i].start, run[j - 1].end, term)
                i = j
                break
        if found is None:
            found = (run[i].start, run[i].end, None)
            i += 1
        matches.append(found)
    return matches


def _is_sentence_start(text: str, position: int) -> bool:
    """True when the term starts a sentence, a line or the text."""
    for k in range(position - 1, -1, -1):
        char = text[k]
        if char == "\n":
            return True
        if char in _SENTENCE_LEAD:
            continue
        return char in _SENTENCE_END
    return True


def _capitalize(value: str) -> str:
    return value[:1].upper() + value[1:] if value else value


def _render_term(
    term: HebrewTerm, settings: HebrewDisplaySettings, sentence_start: bool, show_supplement: bool
) -> str:
    """Markdown of one glossary term in the chosen display mode."""
    vocalized = term.hebrew
    hebrew_form = strip_hebrew_points(term.hebrew) if settings.primary == "unvocalized" else vocalized
    # The transliteration is written as in the glossary (only a sentence start is capitalized).
    translit = _capitalize(term.translit) if term.translit and sentence_start else term.translit

    # Entries such as Torah or HaShem: always the transliteration alone, whatever the settings.
    if term.display_mode == "translit" and translit:
        return translit

    quotation_in_hebrew = term.type == "quotation" and settings.quotations_in_hebrew
    # Primary form: a transliteration falls back to Hebrew while the entry has none.
    primary_is_latin = settings.primary == "translit" and not quotation_in_hebrew and bool(translit)
    primary = translit if primary_is_latin else hebrew_form

    supplement: str | None = None
    if settings.supplement == "translation" and term.translation:
        supplement = term.translation
    elif settings.supplement == "alternate":
        # A long quotation is never transliterated: it stays in Hebrew only.
        if primary_is_latin:
            supplement = vocalized
        elif term.translit and not quotation_in_hebrew and term.type != "quotation":
            supplement = term.translit

    if supplement and show_supplement:
        return f"{primary} ({supplement})"
    return str(primary)


def render_hebrew_terms(markdown: str, terms: Iterable[HebrewTerm], settings: HebrewDisplaySettings) -> str:
    """Markdown with every Hebrew term rendered in the chosen display mode.

    With ``frequency == "first"``, the supplementary form is shown on the first
    occurrence of each term in the text only. Words not found in the glossary
    stay as written (without points for "Hebrew without niqqud").
    """
    if not markdown:
        return markdown
    index = build_hebrew_term_index(terms)
    first_only = settings.frequency == "first"
    seen: set[int] = set()
    parts: list[str] = []
    cursor = 0
    for run in _find_hebrew_runs(markdown):
        for start, end, term in _match_run(run, index):
            parts.append(markdown[cursor:start])
            if term:
                show_supplement = not (first_only and term.id in seen)
                seen.add(term.id)
                parts.append(_render_term(term, settings, _is_sentence_start(markdown, start), show_supplement))
            else:
                original = markdown[start:end]
                parts.append(strip_hebrew_points(original) if settings.primary == "unvocalized" else original)
            cursor = end
    parts.append(markdown[cursor:])
    return "".join(parts)

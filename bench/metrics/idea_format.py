"""idea_format: share of the extracted ideas that respect the instructions checked by the app.

No LLM call. An idea is correct when its type is one of the list and its verbatim is found in the
paragraphs it cites. The ideas dropped by the app (no existing paragraph cited, empty title or summary)
count as incorrect: value = correct ideas / (saved + dropped ideas).

The other columns do not change the value: `verbatim_found` and `length_ok` (the summary has the
number of sentences asked for its type, e.g. "2 à 4 phrases") are rates; `paragraphs_cited` is the
share of the paragraphs of the lesson cited by at least one idea, which shows without any gold when
whole passages were ignored; `ideas` is the number of ideas. The checks are those of the app
(app.services.lesson_ideas.validate_ideas), run by the step: they are read in the output.
"""

from __future__ import annotations

import re
from statistics import mean
from typing import Optional

from bench import ideas as bench_ideas
from bench.metrics import MetricResult
from bench.metrics.text import count_words

HIGHER_IS_BETTER = True
REPORT_DETAILS = {"ideas": None, "verbatim_found": True, "length_ok": True, "paragraphs_cited": True,
                  "dropped_ideas": False}
PERCENT = True
PERCENT_DETAILS = {"verbatim_found", "length_ok", "paragraphs_cited"}
DIGITS = 1
NEEDS_REFERENCE = False

_RANGE = re.compile(r"(\d+)\s*(?:à|-|–)\s*(\d+)\s*phrases?")
_SENTENCE_END = re.compile(r"[.!?…]+[»”\"')\]]*(?=\s|$)")


def count_sentences(text: str) -> int:
    """Approximate: an abbreviation followed by a space counts as an end of sentence."""
    text = text.strip()
    if not text:
        return 0
    ends = [match.end() for match in _SENTENCE_END.finditer(text)]
    return len(ends) + (not ends or ends[-1] < len(text))


def length_ok(summary: str, summary_size: str) -> Optional[bool]:
    """Whether the summary has the number of sentences asked; None when the instruction is not a range."""
    match = _RANGE.search(summary_size)
    return int(match[1]) <= count_sentences(summary) <= int(match[2]) if match else None


def compute(output: str, *, input_text: str, reference: Optional[str] = None,
            options: Optional[dict] = None) -> MetricResult:
    extracted = bench_ideas.parse_output(output)
    ideas, report = extracted.ideas, extracted.validation
    sizes = {entry["name"]: entry["summary_size"] for entry in extracted.idea_types}
    dropped = report.get("dropped_ideas", 0)
    if not ideas:
        return MetricResult(None, {"ideas": 0, "dropped_ideas": dropped})

    lengths = {idea.id: length_ok(idea.summary, sizes.get(idea.idea_type or "", "")) for idea in ideas}
    known_lengths = [value for value in lengths.values() if value is not None]
    citable = {p["id"] for p in bench_ideas.lesson_paragraphs(input_text or "") if not p["is_heading"]}
    cited = {paragraph_id for idea in ideas for paragraph_id in idea.paragraph_ids}
    correct = [idea for idea in ideas if idea.idea_type is not None and idea.verbatim_found]
    return MetricResult(len(correct) / (len(ideas) + dropped), {
        "ideas": len(ideas),
        "parts": len(extracted.parts),
        "verbatim_found": sum(idea.verbatim_found for idea in ideas) / len(ideas),
        "length_ok": sum(known_lengths) / len(known_lengths) if known_lengths else None,
        "paragraphs_cited": len(cited & citable) / len(citable) if citable else None,
        **report,
        "summary_words": round(mean(count_words(idea.summary) for idea in ideas), 1),
        "wrong_lengths": [
            {"id": idea.id, "sentences": count_sentences(idea.summary), "expected": sizes[idea.idea_type]}
            for idea in ideas if lengths[idea.id] is False
        ],
        "uncited_paragraphs": sorted(citable - cited),
    })


# Report (review app): unit of the value and definition of each detail column.
UNIT = '% of the extracted ideas with a type of the list and a verbatim found in the cited paragraphs'
DETAIL_DOCS = {
    'ideas': 'Ideas saved after the checks of the app. Unit: number of ideas.',
    'verbatim_found': 'Share of the ideas whose verbatim is found in the paragraphs they cite. Unit: % of the ideas.',
    'length_ok': 'Share of the summaries with the number of sentences asked for their type (sentences counted approximately). Unit: % of the summaries.',
    'paragraphs_cited': 'Share of the paragraphs of the lesson (headings excluded) cited by at least one idea. Unit: % of the paragraphs.',
    'dropped_ideas': 'Ideas the app refuses to save: no existing paragraph cited, or empty title or summary. Unit: number of ideas.',
}

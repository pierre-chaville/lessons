"""idea_support (judge): are the extracted ideas said in the paragraphs they cite?

The later steps of a synthesis only read the title and the summary of the ideas, and cite the
paragraphs of the ideas they use: a wrong summary or a wrong paragraph ends up in the synthesis.

Judgment (one call per `ideas_per_call` ideas, default 20, stored and reused): the judge reads the
numbered paragraphs of the lesson and, for each idea, gives a verdict, `source_quote` (the passage
that supports it, or the closest one), an `explanation`, and `expected_type`: a better type
than the one chosen, null when the chosen one is acceptable.

Scoring (no call): `supported` = everything is said in the cited paragraphs; `misplaced` = said in the
lesson, but not (or only partly) in the cited paragraphs; `extrapolation`; `contradicted`;
`invented`. The quote is searched in the paragraphs: a supported idea whose quote is in another
paragraph becomes `misplaced`, one whose quote is nowhere in the lesson becomes `unverified`.
Value = (supported + 0.5 x misplaced) / ideas. `type_accuracy` does not change the value.
"""

from __future__ import annotations

import math
from typing import Literal, Optional

from pydantic import BaseModel, Field

from bench import ideas as bench_ideas
from bench import steps
from bench.judge import DEFAULT_EVIDENCE_THRESHOLD, QuoteIndex
from bench.metrics import MetricResult

JUDGE = True
VERSION = 1
JUDGE_OPTIONS = {"ideas_per_call"}
HIGHER_IS_BETTER = True
REPORT_DETAILS = {"misplaced": False, "unsupported": False, "type_accuracy": True}
PERCENT = True
PERCENT_DETAILS = {"type_accuracy"}
DIGITS = 1
NEEDS_REFERENCE = False

DEFAULT_IDEAS_PER_CALL = 20
VALUES = {"supported": 1.0, "misplaced": 0.5}
CATEGORIES = ("supported", "misplaced", "unverified", "extrapolation", "contradicted", "invented", "missing")

PROMPT = """You check the ideas extracted from the edited text of a Jewish studies lesson (in French). The text is
given as numbered paragraphs; each idea cites the paragraphs it comes from. Judge against the text
ONLY, not against your own knowledge. Hebrew words may be written in Hebrew letters in one place and
transliterated in the other: this is not a difference.

For each idea, check its title and its summary as a whole and give:
- `verdict`:
  - `supported`: everything is said or directly implied in the cited paragraphs;
  - `misplaced`: everything is said in the text, but at least one important element is not in the
    cited paragraphs;
  - `extrapolation`: goes beyond what is said (generalization, stronger or different conclusion);
  - `contradicted`: the text says otherwise, or attributes it to someone else;
  - `invented`: an important element is nowhere in the text.
  When several apply, give the most serious one (the last in this list).
- `source_quote`: ALWAYS, the passage of the text that best supports the idea or, for a negative
  verdict, the closest one: one or two sentences of a single paragraph, copied character for
  character (may be shortened with "..."); null only if nothing in the text is related. For
  `misplaced`, quote the passage that is not in the cited paragraphs.
- `explanation`: one sentence in French saying precisely what is wrong; empty for supported.
- `expected_type`: each idea has a type of the list below. Null when it is acceptable (several
  types often are); otherwise the name of the type that clearly fits better, copied from the list.
Give exactly one verdict per idea id.

Types:
{types}

Text of the lesson:
{source}

Ideas:
{ideas}
"""


class SupportVerdict(BaseModel):
    id: int = Field(description="Id of the idea.")
    verdict: Literal["supported", "misplaced", "extrapolation", "contradicted", "invented"]
    source_quote: Optional[str] = Field(description="Passage of the text, exact copy; null if nothing is related.")
    explanation: str = Field(description="One sentence in French; empty for supported.")
    expected_type: Optional[str] = Field(description="Name of a clearly better type; null if the type is acceptable.")


class SupportVerdicts(BaseModel):
    verdicts: list[SupportVerdict]


def check_options(options: dict) -> list[str]:
    problems = []
    threshold = options.get("evidence_threshold", DEFAULT_EVIDENCE_THRESHOLD)
    if not isinstance(threshold, (int, float)) or not 0 < threshold <= 100:
        problems.append(f"'evidence_threshold' must be between 0 and 100, got {threshold!r}")
    per_call = options.get("ideas_per_call", DEFAULT_IDEAS_PER_CALL)
    if not isinstance(per_call, int) or isinstance(per_call, bool) or per_call < 1:
        problems.append(f"'ideas_per_call' must be a positive integer, got {per_call!r}")
    return problems


def _source(input_text: str) -> str:
    return "\n\n".join(p["text"] if p["is_heading"] else f"[{p['id']}] {p['text']}"
                       for p in bench_ideas.lesson_paragraphs(input_text))


def _listing(ideas: list[bench_ideas.ExtractedIdea]) -> str:
    return "\n\n".join(f"{idea.id}. {idea.title}\n   type: {idea.idea_type or 'none'}; cited paragraphs: "
                       f"{', '.join(idea.paragraph_ids)}\n   {idea.summary}" for idea in ideas)


def estimate_tokens(output: str, *, input_text: str, item, options: dict) -> tuple[int, int]:
    """`output` is empty when the generation does not exist yet: about 15 ideas of 200 tokens."""
    if output:
        ideas = bench_ideas.parse_output(output).ideas
        count, idea_tokens = max(1, len(ideas)), steps.approx_tokens(_listing(ideas))
    else:
        count, idea_tokens = 15, 3000
    calls = math.ceil(count / int(options.get("ideas_per_call", DEFAULT_IDEAS_PER_CALL)))
    fixed = steps.approx_tokens(PROMPT) + steps.approx_tokens(_source(input_text or "")) + 600  # 600: the types
    return calls * fixed + idea_tokens, 130 * count


def judge(output: str, *, input_text: str, item=None, options: Optional[dict] = None, judge=None) -> dict:
    extracted = bench_ideas.parse_output(output)
    per_call = int((options or {}).get("ideas_per_call", DEFAULT_IDEAS_PER_CALL))
    types = "\n".join(f"- {entry['name']}: {entry['description']}" for entry in extracted.idea_types)
    source = _source(input_text or "")
    verdicts = []
    for start in range(0, len(extracted.ideas), per_call):
        batch = extracted.ideas[start:start + per_call]
        parsed = judge.ask(SupportVerdicts, PROMPT.format(types=types, source=source, ideas=_listing(batch)))
        ids = {idea.id for idea in batch}
        verdicts += [verdict.model_dump() for verdict in parsed.verdicts if verdict.id in ids]
    return {"verdicts": verdicts}


def compute(output: str, *, input_text: str, reference: Optional[str] = None, options: Optional[dict] = None,
            item=None, judge=None) -> MetricResult:
    """judge + score."""
    judgment = globals()["judge"](output, input_text=input_text, item=item, options=options, judge=judge)
    return score(judgment, output, input_text=input_text, item=item, options=options)


def score(judgment: dict, output: str, *, input_text: str, item=None, options: Optional[dict] = None) -> MetricResult:
    threshold = float((options or {}).get("evidence_threshold", DEFAULT_EVIDENCE_THRESHOLD))
    extracted = bench_ideas.parse_output(output)
    ideas = extracted.ideas
    if not ideas:
        return MetricResult(None, {})
    texts = {p["id"]: p["text"] for p in bench_ideas.lesson_paragraphs(input_text or "")}
    indexes = {paragraph_id: QuoteIndex(text) for paragraph_id, text in texts.items()}
    known_types = {entry["name"] for entry in extracted.idea_types}
    by_id = {verdict["id"]: verdict for verdict in judgment.get("verdicts", [])}

    counts = dict.fromkeys(CATEGORIES, 0)
    rows, judged_types, right_types = [], 0, 0
    for idea in ideas:
        verdict = by_id.get(idea.id)
        quote = (verdict or {}).get("source_quote")
        evidence = [p for p, index in indexes.items() if quote and index.locate(quote, threshold)]
        if quote and not evidence:  # a quote that spans several of the cited paragraphs
            cited = QuoteIndex(" ".join(texts.get(p, "") for p in idea.paragraph_ids))
            evidence = list(idea.paragraph_ids) if cited.locate(quote, threshold) else []
        category = verdict["verdict"] if verdict else "missing"
        if category == "supported" and not evidence:
            category = "unverified"
        elif category == "supported" and not set(evidence) & set(idea.paragraph_ids):
            category = "misplaced"
        counts[category] += 1

        expected = (verdict or {}).get("expected_type")
        expected = expected if expected in known_types and expected != idea.idea_type else None
        if verdict is not None:
            judged_types += 1
            right_types += idea.idea_type is not None and expected is None
        rows.append({
            "id": idea.id, "title": idea.title, "summary": idea.summary, "idea_type": idea.idea_type,
            "expected_type": expected, "paragraph_ids": idea.paragraph_ids, "verdict": category,
            "judge_verdict": (verdict or {}).get("verdict"), "explanation": (verdict or {}).get("explanation") or "",
            "source_quote": quote, "evidence": evidence, "verbatim": idea.verbatim,
            "verbatim_found": idea.verbatim_found,
        })
    return MetricResult(sum(VALUES.get(category, 0.0) * n for category, n in counts.items()) / len(ideas), {
        **counts,
        "unsupported": len(ideas) - counts["supported"] - counts["misplaced"],
        "type_accuracy": right_types / judged_types if judged_types else None,
        "rows": rows,
    })


# Report (review app): unit of the value and definition of each detail column.
UNIT = '% of the ideas said in the paragraphs they cite (an idea said elsewhere in the lesson counts for half)'
DETAIL_DOCS = {
    'misplaced': 'Ideas said in the lesson, but not (or only partly) in the paragraphs they cite. Unit: number of ideas.',
    'unsupported': 'Ideas invented, contradicted, extrapolated, without verdict or whose evidence is not in the lesson. Unit: number of ideas.',
    'type_accuracy': 'Share of the ideas whose type the judge finds acceptable. Unit: % of the ideas.',
}

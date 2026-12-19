"""correction_judge (judge): impact of the serious discrepancies of a correction on the meaning.

The judge assesses discrepancies, not the whole text:

1. Deterministic filtering first (metrics.hebrew.compare_unit, the function of the other Hebrew
   metrics and of the review app colors): only the red and purple discrepancies are judged
   (`wrong_word`, `latin_uncorrected`, `missing`, `french_error`, `drift`). Variants, word forms,
   Latin script, vowel points and minor differences are never sent.
2. One call per lesson and model (split in batches of `batch_size` discrepancies, default 80), the
   discrepancies grouped by segment with the raw transcription, the gold, the output and the
   previous / next gold segments as context (`context_segments`, default 2).
3. For each discrepancy the judge gives its impact on the edited version (severity 0 none, 1 minor,
   2 significant, 3 critical), `recoverable_from_context`, `who_is_right` (gold / model /
   both_acceptable / unsure) and a short explanation.

Scoring (no call, from the stored judgment): a discrepancy is a model error when the judge says the
gold is right or is unsure; `model` (the output is right, the gold is wrong) is a gold suspect and
`both_acceptable` is not an error. Rates per 1,000 words of the gold:

- value = `weighted_error_score`: sum of the severities of the model errors per 1,000 words
- `critical_errors`, `significant_errors`: model errors of severity 3 / 2 per 1,000 words
- `unrecoverable_rate`: share of the model errors that the edition cannot recover from context
- `gold_suspects`: discrepancies where the output is right rather than the gold (listed in
  `gold_suspect_list`: the gold review queue)

The judgment stores the judged discrepancies with their verdict: it is reused while the output, the
gold (corrected.md) and the judge options are the same. A change of the app glossary does not
trigger a new judgment (the discrepancies judged are those of the judgment time).

Options (all change the judgment): context_segments, batch_size, and the options of the analysis
glossary, case_sensitive, one_letter_variants, align (as wer_french).

Multimodal transcription (task `transcription`, options set by score.TASK_METRIC_DEFAULTS:
`task: transcription`, `align: time`): there is no raw transcription. The discrepancies are grouped
by audio chunk (text.time_units) and the prompt says the text was transcribed from the audio. With
`asr_context: true` (default false, so as not to bias the judge towards the ASR), the ASR transcript
of the same time span (initial.md) is shown as a hint, as the raw transcription of a correction.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal, Optional

from pydantic import BaseModel, Field

from bench import steps
from bench.dataset import _format_seconds, format_transcript, parse_transcript
from bench.metrics import MetricResult
from bench.metrics.audience import has_audience_tags
from bench.metrics.hebrew import HE_TOKEN, LABELS, SEVERITIES, analyze, check_glossary_option, doubts
from bench.metrics.text import aligned_units, check_align_option, segment_text

JUDGE = True
VERSION = 1
JUDGE_OPTIONS = {"context_segments", "batch_size", "glossary", "case_sensitive", "one_letter_variants", "align",
                 "task", "asr_context"}
TASKS = ("correction", "transcription")
HIGHER_IS_BETTER = False
REPORT_DETAILS = {"critical_errors": False, "significant_errors": False, "unrecoverable_rate": False,
                  "gold_suspects": None}
PERCENT = False
PERCENT_DETAILS = {"unrecoverable_rate"}
DIGITS = 1
NEEDS_REFERENCE = False  # the gold comes from the dataset item (corrected.md)

JUDGED_CATEGORIES = SEVERITIES["error"] + SEVERITIES["drift"]
MODEL_ERROR = ("gold", "unsure")  # who_is_right values counted as an error of the model
TOKENS_PER_VERDICT = 90
WHOLE_TEXT = "whole text"

PROMPT = """You evaluate the automatic correction of the transcription of a Jewish studies lesson given in French
by a Rav. The raw speech-to-text transcription was corrected by a model; a human-reviewed version (the
gold) is the reference. The corrected text is then turned into an edited long-form version of the lesson.
In the correction, Hebrew words and expressions are written in Hebrew script with vowel points (a
transliteration in Latin script of the right word is acceptable but not expected).

Below are the discrepancies between the model output and the gold that a deterministic comparison found
serious, grouped by segment. Harmless differences (spelling variants, vowel points, word forms, Latin
transliteration of the right word) were already filtered out. `⟨HE⟩` stands for a Hebrew passage (the
Hebrew words are compared separately). For each discrepancy, judge its impact on the edited version:

severity:
- 0 none: same meaning, difference in form only (e.g. `Torah` instead of `תּוֹרָה`)
- 1 minor: grammatical or agreement error with no impact on comprehension; the editing stage will
  correct it (e.g. `dit` / `disent`, `de l'עֹמֶר`)
- 2 significant: information is lost or a passage becomes unclear, but the intended meaning can be
  recovered from the context (e.g. `l'échappement` left unchanged instead of `שָׁבוּעוֹת`)
- 3 critical: the meaning is altered: a different concept, source or person, or fabricated content;
  the error will propagate as a false statement (e.g. `סְפִירַת הָעֹמֶר` instead of `פֶּסַח`)

recoverable_from_context: true when an editor reading the output alone (without the audio) would
still understand what the Rav meant (a word left unchanged whose meaning is obvious from the
sentence); false when a concept, a source or a person is replaced by another, or content is lost or made up.

who_is_right: `gold` (the gold is right, the output is wrong), `model` (the output is right and the
gold is wrong, e.g. a mistake in the reviewed text: use the raw transcription and the context),
`both_acceptable` (both are correct, e.g. `dit` or `disent` after `חֲזַ״ל`), `unsure`.
Rate the severity of the output whoever is right (0 when the output is right or acceptable).

explanation: one or two sentences in English: what changes in the meaning, and why it is (not) recoverable.

Give exactly one verdict per discrepancy id.

{segments}
"""

_CORRECTION_INTRO = """You evaluate the automatic correction of the transcription of a Jewish studies lesson given in French
by a Rav. The raw speech-to-text transcription was corrected by a model; a human-reviewed version (the
gold) is the reference. The corrected text is then turned into an edited long-form version of the lesson.
In the correction, Hebrew words and expressions are written in Hebrew script with vowel points (a
transliteration in Latin script of the right word is acceptable but not expected)."""
_TRANSCRIPTION_INTRO = """You evaluate the transcription of a Jewish studies lesson given in French by a Rav, made by a
multimodal model directly from the audio (one call per audio chunk of about a minute). A human-reviewed
transcription (the gold) is the reference. The transcription is then turned into an edited long-form
version of the lesson. Hebrew words and expressions must be written in Hebrew script with vowel points
(a transliteration in Latin script of the right word is a breach of the instructions, not a change of
meaning)."""
_CORRECTION_HINT = "gold is wrong, e.g. a mistake in the reviewed text: use the raw transcription and the context)"
_TRANSCRIPTION_HINT = ("gold is wrong, e.g. a mistake in the reviewed text or words the reviewed text left out: "
                       "use the context, and the ASR transcription when given)")
_GROUPED_BY = "grouped by segment."
assert all(PROMPT.count(part) == 1 for part in (_CORRECTION_INTRO, _CORRECTION_HINT, _GROUPED_BY))
TRANSCRIPTION_PROMPT = (PROMPT.replace(_CORRECTION_INTRO, _TRANSCRIPTION_INTRO)
                        .replace(_CORRECTION_HINT, _TRANSCRIPTION_HINT)
                        .replace(_GROUPED_BY, "grouped by audio chunk."))


def prompt_template(options: dict) -> str:
    return TRANSCRIPTION_PROMPT if options.get("task", "correction") == "transcription" else PROMPT


class Verdict(BaseModel):
    diff_id: int = Field(description="Id of the discrepancy.")
    severity: Literal[0, 1, 2, 3]
    recoverable_from_context: bool
    who_is_right: Literal["gold", "model", "both_acceptable", "unsure"]
    explanation: str = Field(description="One or two sentences in English.")


class Verdicts(BaseModel):
    verdicts: list[Verdict]


@dataclass
class Discrepancy:
    id: int
    unit: int  # index of the segment
    category: str
    gold: str  # gold words of the discrepancy
    output: str  # output words of the discrepancy
    segment: str  # "1m 53s - 1m 55s"

    @property
    def label(self) -> str:
        return f"{LABELS[self.category]}: {self.gold or '∅'} → {self.output or '∅'}"


def check_options(options: dict) -> list[str]:
    problems = check_glossary_option(options)
    for name in ("case_sensitive", "one_letter_variants", "asr_context"):
        if not isinstance(options.get(name, False), bool):
            problems.append(f"'{name}' must be true or false")
    if options.get("task", "correction") not in TASKS:
        problems.append(f"'task' must be one of {list(TASKS)}, got {options.get('task')!r}")
    for name, minimum in (("context_segments", 0), ("batch_size", 1)):
        value = options.get(name, minimum)
        if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
            problems.append(f"'{name}' must be an integer >= {minimum}, got {value!r}")
    return problems


def _gold(item) -> str:
    return format_transcript((item.corrected if item is not None else None) or [])


def _asr(item, options: dict) -> Optional[str]:
    """ASR transcript (initial.md) shown to the judge of a transcription (option asr_context)."""
    if not options.get("asr_context") or item is None or not item.initial:
        return None
    return format_transcript(item.initial)


def judge_inputs(item, options: Optional[dict] = None) -> str:
    """The judgment depends on the gold: corrected.md changes (e.g. fixed in the review app) -> new
    judgment; and on initial.md when it is shown to the judge (asr_context)."""
    text = _gold(item)
    if has_audience_tags(text):
        # the audience tags are no longer compared (text.strip_audience_tags): the judgments made
        # while they were are made again
        text += "\n\0audience tags stripped"
    asr = _asr(item, options or {})
    if asr is not None:
        text += "\n\0asr\n" + asr
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Discrepancies
# --------------------------------------------------------------------------- #


def _words(words: list[str]) -> str:
    return " ".join("[Hebrew]" if w == HE_TOKEN else w for w in words)


@dataclass
class UnitDiscrepancy:
    """A red / purple discrepancy of one segment, with the Term / FrenchEdit objects it comes from
    (the review app marks their words with the verdict)."""

    position: int  # output index (order in the segment)
    category: str
    gold: str
    output: str
    sources: tuple

    @property
    def key(self) -> tuple[str, str, str]:
        """Identifies the discrepancy within its segment (verdicts are matched on it)."""
        return self.category, self.gold, self.output


def unit_discrepancies(unit) -> list[UnitDiscrepancy]:
    """The discrepancies of one segment (metrics.hebrew.UnitAnalysis) sent to the judge, in order."""
    missing = [t for t in unit.terms if t.category == "missing"]
    items = [UnitDiscrepancy(t.output_index if t.output_index is not None else t.gap_at, t.category, t.gold,
                             t.output or "", (t,))
             for t in unit.terms if t.category in JUDGED_CATEGORIES and t.category != "missing"]
    for edit in unit.edits:
        if edit.category not in JUDGED_CATEGORIES:
            continue
        first = edit.output_tokens[0] if edit.output_tokens else edit.gap_at
        last = edit.output_tokens[-1] + 1 if edit.output_tokens else edit.gap_at
        # A Hebrew passage replaced by French words is one discrepancy: the missing Hebrew words
        # at that place take the ⟨HE⟩ tokens of the edit.
        inside = [t for t in missing if first <= t.gap_at <= last]
        words, sources = [], [edit]
        for word in edit.gold:
            if word == HE_TOKEN and inside:
                term = inside.pop(0)
                missing.remove(term)
                sources.append(term)
                words.append(term.gold)
            else:
                words.append(word)
        items.append(UnitDiscrepancy(first, edit.category, _words(words), _words(edit.output), tuple(sources)))
    items += [UnitDiscrepancy(t.gap_at, "missing", t.gold, "", (t,)) for t in missing]
    return sorted(items, key=lambda d: d.position)


def segment_label(start: int, end: int) -> str:
    return f"{_format_seconds(start)} - {_format_seconds(end)}"


def discrepancies(output: str, gold: str, input_text: str, options: dict):
    """(analysis, red and purple discrepancies) of an output, numbered from 1."""
    analysis = analyze(output, gold, input_text or "", bool(options.get("glossary", True)),
                       bool(options.get("case_sensitive", False)), bool(options.get("one_letter_variants", True)),
                       options.get("align", "segment"))
    found: list[Discrepancy] = []
    for index, unit in enumerate(analysis.units):
        spanned = analysis.alignment is not None and unit.start is not None and unit.end is not None
        label = segment_label(unit.start, unit.end) if spanned else WHOLE_TEXT
        for d in unit_discrepancies(unit):
            found.append(Discrepancy(len(found) + 1, index, d.category, d.gold, d.output, label))
    return analysis, found


def _doubt_lines(raw: str) -> list[str]:
    clean, spans = doubts(raw)
    lines = []
    for span in spans:
        alternatives = span.attributes.get("alt")
        lines.append(f"  (the reviewer was unsure of «{clean[span.start:span.end]}»"
                     + (f"; alternatives: {' | '.join(alternatives.split('|'))})" if alternatives else ")"))
    return lines


def _time_block(own: list[Discrepancy], unit, gold_segments, asr: Optional[str], context: int) -> list[str]:
    """Lines of an audio chunk (time unit): context = the gold segments before / after the chunk."""
    lines = [f"### Audio chunk [{own[0].segment}]"]
    if unit.gold_indices:
        before = gold_segments[max(0, unit.gold_indices[0] - context):unit.gold_indices[0]]
        after = gold_segments[unit.gold_indices[-1] + 1:unit.gold_indices[-1] + 1 + context]
    else:  # no gold segment in the chunk: the neighbours in time
        before = [s for s in gold_segments if s.end <= unit.start][-context:] if context else []
        after = [s for s in gold_segments if s.start >= unit.end][:context]
    lines += [f"previous (gold): {segment_text(s.text)}" for s in before]
    if asr is not None:
        heard = " ".join(segment_text(s.text) for s in parse_transcript(asr)[0]
                         if unit.start <= (s.start + s.end) / 2 < unit.end)  # grouped as the gold
        if heard:
            lines.append(f"ASR transcription (another speech-to-text system, may be wrong): {heard}")
    in_chunk = [gold_segments[g] for g in unit.gold_indices]
    lines.append(f"gold: {' '.join(segment_text(s.text) for s in in_chunk) or '(nothing)'}")
    for s in in_chunk:
        lines += _doubt_lines(s.text)
    lines.append(f"output: {unit.texts[1] or '(nothing: no text for this audio chunk)'}")
    lines += [f"next (gold): {segment_text(s.text)}" for s in after]
    return lines


def _segments_text(found: list[Discrepancy], gold: str, output: str, input_text: str, context: int,
                   align: str = "segment", asr: Optional[str] = None) -> str:
    gold_segments, _ = parse_transcript(gold)
    output_segments, _ = parse_transcript(output)
    initial = {s.start: s.text for s in parse_transcript(input_text or "")[0]}
    units, alignment = aligned_units(gold, output, align)
    blocks = []
    for unit in sorted({d.unit for d in found}):
        own = [d for d in found if d.unit == unit]
        if own[0].segment == WHOLE_TEXT:  # output not segment-aligned: whole texts
            lines = ["### Whole text", f"gold: {segment_text(gold)}", f"output: {segment_text(output)}"]
        elif alignment == "time":
            lines = _time_block(own, units[unit], gold_segments, asr, context)
        else:
            g = gold_segments[unit]
            lines = [f"### Segment [{own[0].segment}]"]
            for s in gold_segments[max(0, unit - context):unit]:
                lines.append(f"previous (gold): {segment_text(s.text)}")
            if g.start in initial:
                lines.append(f"raw transcription: {segment_text(initial[g.start])}")
            lines.append(f"gold: {segment_text(g.text)}")
            lines += _doubt_lines(g.text)
            lines.append(f"output: {segment_text(output_segments[unit].text)}")
            for s in gold_segments[unit + 1:unit + 1 + context]:
                lines.append(f"next (gold): {segment_text(s.text)}")
        lines.append("discrepancies:")
        lines += [f"  {d.id}. {d.label}" for d in own]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _batches(found: list[Discrepancy], size: int) -> list[list[Discrepancy]]:
    """Batches of about `size` discrepancies, a segment never split."""
    batches: list[list[Discrepancy]] = [[]]
    for unit in sorted({d.unit for d in found}):
        own = [d for d in found if d.unit == unit]
        if batches[-1] and len(batches[-1]) + len(own) > size:
            batches.append([])
        batches[-1].extend(own)
    return [b for b in batches if b]


# --------------------------------------------------------------------------- #
# Judge and score
# --------------------------------------------------------------------------- #


CHUNK_SECONDS = 60  # audio chunk of a multimodal transcription (the app's target), for the estimate
VERDICTS_PER_CHUNK = 6


def _text_args(gold: str, output: str, item, options: dict) -> dict:
    return {"align": options.get("align", "segment"), "asr": _asr(item, options)}


def estimate_tokens(output: str, *, input_text: str, item, options: dict) -> tuple[int, int]:
    options = options or {}
    gold = _gold(item)
    context = int(options.get("context_segments", 2))
    prompt = prompt_template(options)
    if output.strip() == gold.strip():  # not generated yet (estimated from the gold)
        segments, _ = parse_transcript(gold)
        per_segment = sum(steps.approx_tokens(s.text) for s in segments) / max(1, len(segments))
        if options.get("align") == "time" and segments:
            # every audio chunk has discrepancies: the chunk (gold + output, ASR) and its context
            n_chunks = max(1, round((segments[-1].end - segments[0].start) / CHUNK_SECONDS))
            per_chunk = len(segments) / n_chunks * per_segment
            tokens_in = steps.approx_tokens(prompt) + int(n_chunks * (per_chunk * (2 + bool(options.get("asr_context")))
                                                                      + 2 * context * per_segment))
            return tokens_in, n_chunks * VERDICTS_PER_CHUNK * TOKENS_PER_VERDICT
        n_segments = max(1, len(segments) // 8)  # assume 1 segment in 8
        tokens_in = steps.approx_tokens(prompt) + int(n_segments * per_segment * (4 + 2 * context))
        return tokens_in, n_segments * 2 * TOKENS_PER_VERDICT
    _, found = discrepancies(output, gold, input_text, options)
    if not found:
        return 0, 0
    batches = _batches(found, int(options.get("batch_size", 80)))
    text = _segments_text(found, gold, output, input_text, context, **_text_args(gold, output, item, options))
    return steps.approx_tokens(prompt) * len(batches) + steps.approx_tokens(text), len(found) * TOKENS_PER_VERDICT


def judge(output: str, *, input_text: str, item=None, options: Optional[dict] = None, judge=None) -> dict:
    options = options or {}
    gold = _gold(item)
    analysis, found = discrepancies(output, gold, input_text, options)
    words = sum(len(u.gold) for u in analysis.units)
    verdicts: list[dict] = []
    context = int(options.get("context_segments", 2))
    template, text_args = prompt_template(options), _text_args(gold, output, item, options)
    for batch in _batches(found, int(options.get("batch_size", 80))):
        prompt = template.format(segments=_segments_text(batch, gold, output, input_text, context, **text_args))
        verdicts += [v.model_dump() for v in judge.ask(Verdicts, prompt).verdicts]
    return {
        "gold_words": words,
        "discrepancies": [{"id": d.id, "segment": d.segment, "category": d.category, "gold": d.gold,
                           "output": d.output} for d in found],
        "verdicts": verdicts,
    }


def compute(output: str, *, input_text: str, reference: Optional[str] = None, options: Optional[dict] = None,
            item=None, judge=None) -> MetricResult:
    """judge + score."""
    judgment = globals()["judge"](output, input_text=input_text, item=item, options=options, judge=judge)
    return score(judgment, output, input_text=input_text, item=item, options=options)


def score(judgment: dict, output: str, *, input_text: str, item=None, options: Optional[dict] = None) -> MetricResult:
    words = judgment.get("gold_words") or 0
    if not words:
        return MetricResult(None, {"gold_words": 0})
    per_1000 = 1000 / words
    by_id = {v["diff_id"]: v for v in judgment.get("verdicts", [])}
    severity_counts = {str(s): 0 for s in range(4)}
    who = {"gold": 0, "model": 0, "both_acceptable": 0, "unsure": 0}
    weighted = unrecoverable = model_errors = 0
    judged, missing, suspects = [], [], []
    for d in judgment.get("discrepancies", []):
        verdict = by_id.get(d["id"])
        if verdict is None:
            missing.append(d["id"])
            continue
        who[verdict["who_is_right"]] += 1
        entry = {**d, **{k: verdict[k] for k in ("severity", "recoverable_from_context", "who_is_right",
                                                  "explanation")}}
        entry["model_error"] = verdict["who_is_right"] in MODEL_ERROR
        judged.append(entry)
        if verdict["who_is_right"] == "model":
            suspects.append(entry)
        if not entry["model_error"]:
            continue
        model_errors += 1
        severity_counts[str(verdict["severity"])] += 1
        weighted += verdict["severity"]
        unrecoverable += not verdict["recoverable_from_context"]
    details = {
        "gold_words": words,
        "discrepancies": len(judgment.get("discrepancies", [])),
        "model_errors": model_errors,
        "critical_errors": severity_counts["3"] * per_1000,
        "significant_errors": severity_counts["2"] * per_1000,
        "unrecoverable_rate": unrecoverable / model_errors if model_errors else 0.0,
        "gold_suspects": len(suspects),
        "severity_counts": severity_counts,
        "who_is_right": who,
        "missing_verdicts": missing,
        "gold_suspect_list": suspects,
        "verdicts": sorted(judged, key=lambda e: (-e["severity"] * e["model_error"], e["id"])),
    }
    return MetricResult(weighted * per_1000, details)


# Report (review app): unit of the value and definition of each detail column.
UNIT = 'severity points per 1,000 words of the gold (sum of the severities 0-3 of the model errors)'
DETAIL_DOCS = {
    'critical_errors': 'Model errors judged critical (severity 3: meaning altered, other concept, source or person, made-up content). Unit: per 1,000 words of the gold.',
    'significant_errors': 'Model errors judged significant (severity 2: information lost or unclear, recoverable from context). Unit: per 1,000 words of the gold.',
    'unrecoverable_rate': 'Share of the model errors the edition cannot recover from context (recoverable_from_context = false). Unit: % of the model errors.',
    'gold_suspects': 'Discrepancies where the judge says the output is right and the gold is wrong: to review in corrected.md. Unit: number of discrepancies.',
}

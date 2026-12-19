"""audience_judge (judge): impact of the audience detection mistakes on the edited version.

The judge assesses the mistakes of audience_detection, not the whole text:

1. Deterministic first (metrics/audience.py): the runs of aligned words given to the wrong speaker,
   `missed` (audience words left to the Rav) or `false` (words of the Rav marked as audience), with
   `boundary` when the intervention is found but not its limits. Runs under `min_words` aligned
   words (default 1: all) are not sent. Words lost or added are not audience mistakes (the other
   metrics score them).
2. One call per lesson and model (batches of `batch_size` mistakes, default 60, an audio chunk
   never split), the mistakes grouped by audio chunk with the gold and the output of the chunk,
   audience tags kept, and `context_segments` (default 2) gold segments before and after.
3. For each mistake the judge gives its impact on the edited version (severity 0 none, 1 minor,
   2 significant, 3 critical: a statement of the audience, often a wrong answer the Rav then
   corrects, presented as his teaching, or his teaching taken away from him), `who_is_right`
   (gold / model / both_acceptable / unsure) and a short explanation.

Scoring (no call, from the stored judgment): a mistake is a model error when the judge says the
gold is right or is unsure; `model` is a gold suspect (tags to fix in corrected.md) and
`both_acceptable` is not an error.

- value = sum of the severities of the model errors per 1,000 words of the gold
- `critical`, `significant`: model errors of severity 3 / 2 (number of mistakes)
- `gold_suspects`: mistakes where the output is right rather than the gold

The judgment is reused while the output, the gold (corrected.md) and the judge options are the
same. Options (all change the judgment): context_segments, batch_size, min_words, align (default
time).
"""

from __future__ import annotations

import hashlib
from typing import Literal, Optional

from pydantic import BaseModel, Field

from bench import steps
from bench.dataset import format_transcript, parse_transcript
from bench.metrics import MetricResult
from bench.metrics.audience import KIND_LABELS, AudienceAnalysis, Mistake, analyze_audience
from bench.metrics.text import check_align_option, segment_text

JUDGE = True
VERSION = 1
JUDGE_OPTIONS = {"context_segments", "batch_size", "min_words", "align"}
DEFAULTS = {"align": "time", "context_segments": 2, "batch_size": 60, "min_words": 1}
HIGHER_IS_BETTER = False
REPORT_DETAILS = {"critical": False, "significant": False, "gold_suspects": None}
PERCENT = False
PERCENT_DETAILS: set[str] = set()
DIGITS = 1
NEEDS_REFERENCE = False  # the gold comes from the dataset item (corrected.md)
MODEL_ERROR = ("gold", "unsure")
TOKENS_PER_VERDICT = 80
WHOLE_TEXT = "whole text"

PROMPT = """You evaluate how a transcription of a Jewish studies lesson given in French by a Rav tells the speakers
apart. A multimodal model transcribed the audio (one call per audio chunk of about a minute) and had to
wrap every voice other than the Rav (students, audience) in <audience>...</audience>. A human-reviewed
transcription (the gold) is the reference, with the same tags. The transcription is then turned into an
edited long-form version of the lesson, written as the Rav's teaching: the interventions of the audience
are rephrased as questions or remarks of a student, or left out.

Below are the mistakes found by a deterministic comparison of the tags, grouped by audio chunk. Each is a
run of words given to the wrong speaker:
- "audience words given to the Rav": the gold marks them as audience, the output does not
- "words of the Rav marked as audience": the output marks them as audience, the gold does not
`boundary` means the intervention itself was found and only its limits differ.
Words that differ between the gold and the output are transcription errors judged elsewhere: judge only
who speaks.

For each mistake, judge its impact on the edited version:

severity:
- 0 none: nothing changes for the edition (a backchannel such as `oui`, `d'accord`, `hmm`; a word or two
  at the limit of an intervention; a greeting)
- 1 minor: the speaker is wrong but the passage reads the same (a short question the Rav repeats or
  answers right away, so its author is obvious from the context)
- 2 significant: the passage becomes confusing (a question or remark of a student merged into the Rav's
  speech, an exchange hard to follow), but a careful editor can still tell who said what
- 3 critical: the edition would misstate the Rav's teaching: a statement of the audience, typically a
  wrong answer or an objection that the Rav corrects or refutes, presented as the Rav's own words; or
  part of the Rav's teaching (an explanation, a source, a conclusion) given to the audience, so it may
  be dropped or attributed to a student

who_is_right: `gold` (the gold is right, the output is wrong), `model` (the output is right and the gold
is wrong, e.g. the reviewer forgot or misplaced a tag: use the content and the flow of the dialogue),
`both_acceptable` (either attribution is defensible, e.g. a word said by both, a limit falling inside a
pause), `unsure`. Rate the severity of the output whoever is right (0 when the output is right or
acceptable).

explanation: one or two sentences in English: what the edited version would get wrong, or why nothing.

Give exactly one verdict per mistake id.

{chunks}
"""


class Verdict(BaseModel):
    mistake_id: int = Field(description="Id of the mistake.")
    severity: Literal[0, 1, 2, 3]
    who_is_right: Literal["gold", "model", "both_acceptable", "unsure"]
    explanation: str = Field(description="One or two sentences in English.")


class Verdicts(BaseModel):
    verdicts: list[Verdict]


def _options(options: Optional[dict]) -> dict:
    return {**DEFAULTS, **(options or {})}


def check_options(options: dict) -> list[str]:
    problems = check_align_option(options, DEFAULTS["align"])
    for name, minimum in (("context_segments", 0), ("batch_size", 1), ("min_words", 1)):
        value = options.get(name, DEFAULTS[name])
        if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
            problems.append(f"'{name}' must be an integer >= {minimum}, got {value!r}")
    return problems


def _gold(item) -> str:
    return format_transcript((item.corrected if item is not None else None) or [])


def judge_inputs(item, options: Optional[dict] = None) -> str:
    """The judgment depends on the gold: corrected.md changes -> new judgment."""
    return hashlib.sha256(_gold(item).encode("utf-8")).hexdigest()


def mistakes(output: str, gold: str, options: dict) -> tuple[AudienceAnalysis, list[tuple[int, Mistake]]]:
    """(analysis, [(id, mistake)]) of the mistakes sent to the judge, numbered from 1."""
    analysis = analyze_audience(output, gold, options["align"])
    sent = [m for m in analysis.mistakes if m.words >= options["min_words"]]
    return analysis, list(enumerate(sent, 1))


def _label(mistake: Mistake) -> str:
    boundary = " (boundary)" if mistake.boundary else ""
    return (f"{KIND_LABELS[mistake.kind]}{boundary}: gold «{mistake.gold or '∅'}» / output "
            f"«{mistake.output or '∅'}»")


def _chunk_block(analysis: AudienceAnalysis, unit_index: int, own: list[tuple[int, Mistake]], gold: str,
                 context: int) -> str:
    """Lines of an audio chunk: context = the gold segments before / after it, tags kept."""
    unit = analysis.units[unit_index]
    before, after = [], []
    if analysis.alignment is None:
        header = "### Whole text"
    else:
        header = f"### Audio chunk [{unit.time}]"
        segments = parse_transcript(gold)[0]
        indices = unit.unit.gold_indices
        if indices:
            before = segments[max(0, indices[0] - context):indices[0]]
            after = segments[indices[-1] + 1:indices[-1] + 1 + context]
        elif context:  # no gold segment in the chunk: the neighbours in time
            before = [s for s in segments if s.end <= unit.unit.start][-context:]
            after = [s for s in segments if s.start >= unit.unit.end][:context]
    lines = [header]
    lines += [f"previous (gold): {segment_text(s.text, keep_audience=True)}" for s in before]
    lines.append(f"gold: {unit.unit.texts[0] or '(nothing)'}")
    lines.append(f"output: {unit.unit.texts[1] or '(nothing)'}")
    lines += [f"next (gold): {segment_text(s.text, keep_audience=True)}" for s in after]
    lines.append("mistakes:")
    lines += [f"  {i}. {_label(m)}" for i, m in own]
    return "\n".join(lines)


def _batches(found: list[tuple[int, Mistake]], size: int) -> list[list[tuple[int, Mistake]]]:
    """Batches of about `size` mistakes, an audio chunk never split."""
    batches: list[list[tuple[int, Mistake]]] = [[]]
    for unit in sorted({m.unit for _, m in found}):
        own = [(i, m) for i, m in found if m.unit == unit]
        if batches[-1] and len(batches[-1]) + len(own) > size:
            batches.append([])
        batches[-1].extend(own)
    return [b for b in batches if b]


def _prompt(analysis: AudienceAnalysis, batch: list[tuple[int, Mistake]], gold: str, context: int) -> str:
    blocks = [_chunk_block(analysis, unit, [(i, m) for i, m in batch if m.unit == unit], gold, context)
              for unit in sorted({m.unit for _, m in batch})]
    return PROMPT.format(chunks="\n\n".join(blocks))


def estimate_tokens(output: str, *, input_text: str, item, options: dict) -> tuple[int, int]:
    options = _options(options)
    gold = _gold(item)
    analysis, found = mistakes(output, gold, options)
    if output.strip() == gold.strip():  # not generated yet (estimated from the gold): every intervention a mistake
        chunks = {i.unit for i in analysis.gold_interventions}
        text = sum(steps.approx_tokens(analysis.units[u].unit.texts[0]) for u in chunks)
        n_found = len(analysis.gold_interventions)
    else:
        if not found:
            return 0, 0
        chunks = {m.unit for _, m in found}
        text = sum(steps.approx_tokens(analysis.units[u].unit.texts[0]) for u in chunks)
        n_found = len(found)
    if not n_found:
        return 0, 0
    per_segment = 40  # tokens of a ~2 s gold segment of context
    tokens_in = steps.approx_tokens(PROMPT) + 2 * text + len(chunks) * 2 * options["context_segments"] * per_segment
    return tokens_in, n_found * TOKENS_PER_VERDICT


def judge(output: str, *, input_text: str, item=None, options: Optional[dict] = None, judge=None) -> dict:
    options = _options(options)
    gold = _gold(item)
    analysis, found = mistakes(output, gold, options)
    verdicts: list[dict] = []
    for batch in _batches(found, options["batch_size"]):
        prompt = _prompt(analysis, batch, gold, options["context_segments"])
        verdicts += [v.model_dump() for v in judge.ask(Verdicts, prompt).verdicts]
    return {
        "gold_words": sum(len(u.gold) for u in analysis.units),
        "mistakes": [{"id": i, "time": m.time, "kind": m.kind, "boundary": m.boundary, "words": m.words,
                      "gold": m.gold, "output": m.output} for i, m in found],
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
    by_id = {v["mistake_id"]: v for v in judgment.get("verdicts", [])}
    severity_counts = {str(s): 0 for s in range(4)}
    who = {"gold": 0, "model": 0, "both_acceptable": 0, "unsure": 0}
    weighted = model_errors = 0
    judged, missing, suspects = [], [], []
    for m in judgment.get("mistakes", []):
        verdict = by_id.get(m["id"])
        if verdict is None:
            missing.append(m["id"])
            continue
        who[verdict["who_is_right"]] += 1
        entry = {**m, **{k: verdict[k] for k in ("severity", "who_is_right", "explanation")}}
        entry["model_error"] = verdict["who_is_right"] in MODEL_ERROR
        judged.append(entry)
        if verdict["who_is_right"] == "model":
            suspects.append(entry)
        if not entry["model_error"]:
            continue
        model_errors += 1
        severity_counts[str(verdict["severity"])] += 1
        weighted += verdict["severity"]
    details = {
        "gold_words": words,
        "mistakes": len(judgment.get("mistakes", [])),
        "model_errors": model_errors,
        "critical": severity_counts["3"],
        "significant": severity_counts["2"],
        "gold_suspects": len(suspects),
        "severity_counts": severity_counts,
        "who_is_right": who,
        "missing_verdicts": missing,
        "gold_suspect_list": suspects,
        "verdicts": sorted(judged, key=lambda e: (-e["severity"] * e["model_error"], e["id"])),
    }
    return MetricResult(weighted * 1000 / words, details)


# Report (review app): unit of the value and definition of each detail column.
UNIT = 'severity points per 1,000 words of the gold (sum of the severities 0-3 of the audience mistakes of the model)'
DETAIL_DOCS = {
    'critical': 'Audience mistakes judged critical (severity 3: a statement of the audience presented as the Rav\'s teaching, or his teaching given to the audience). Unit: number of mistakes.',
    'significant': 'Audience mistakes judged significant (severity 2: passage confusing, who said what still recoverable). Unit: number of mistakes.',
    'gold_suspects': 'Mistakes where the judge says the output is right and the gold tags are wrong: to review in corrected.md. Unit: number of mistakes.',
}

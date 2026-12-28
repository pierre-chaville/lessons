"""audience_detection: how well the transcription tells the audience from the Rav, word by word
(F1 of the audience words).

The gold and the output mark every voice other than the Rav with `<audience>...</audience>` (a
gold segment tagged `[audience]` counts as wrapped whole). Per unit (option align, default `time`:
one unit per audio chunk, text.time_units), the words are aligned and each aligned pair is
compared (metrics/audience.py): words lost or added are transcription errors, scored by the other
metrics, not here.

- precision = aligned words both give to the audience / aligned words the output gives to it
- recall = aligned words both give to the audience / aligned words the gold gives to it

Value = F1 = 2 tp / (2 tp + fp + fn); None when neither text has audience words (a lesson
without audience and an output without tags: nothing to score), 0 when only the output has some.

Details: `missed_interventions` counts the gold interventions (runs of audience words) not
detected: less than half of their aligned words given to the audience; `false_interventions` the
output interventions with less than half of their aligned words audience in the gold (the Rav
marked as audience). `mistakes` lists every run of words given to the wrong speaker, with its
kind (`missed` / `false`) and `boundary` (next to words both give to the audience: the
intervention is found, not its limits); audience_judge rates their impact.

Options: align (default time).
"""

from __future__ import annotations

from typing import Optional

from bench.metrics import MetricResult
from bench.metrics.audience import analyze_audience
from bench.metrics.text import check_align_option

HIGHER_IS_BETTER = True
PERCENT = True
REPORT_DETAILS = {"precision": True, "recall": True, "missed_interventions": False, "false_interventions": False}
PERCENT_DETAILS = {"precision", "recall", "intervention_recall"}
DEFAULTS = {"align": "time"}
MAX_LISTED = 40


def check_options(options: dict) -> list[str]:
    return check_align_option(options, DEFAULTS["align"])


def _ratio(numerator: int, denominator: int) -> Optional[float]:
    return numerator / denominator if denominator else None


def compute(output: str, *, input_text: str = "", reference: str, options: Optional[dict] = None) -> MetricResult:
    options = {**DEFAULTS, **(options or {})}
    analysis = analyze_audience(output, reference, options["align"])
    c = analysis.confusion()
    gold_counted = [i for i in analysis.gold_interventions if i.agreed is not None]
    detected = sum(i.detected for i in gold_counted)
    missed = [i for i in gold_counted if not i.detected]
    false = [i for i in analysis.output_interventions if i.agreed is not None and not i.detected]
    details = {
        "precision": _ratio(c["tp"], c["tp"] + c["fp"]),
        "recall": _ratio(c["tp"], c["tp"] + c["fn"]),
        **c,
        "gold_audience_words": sum(w.audience for u in analysis.units for w in u.gold),
        "output_audience_words": sum(w.audience for u in analysis.units for w in u.output),
        "gold_interventions": len(analysis.gold_interventions),
        "gold_interventions_unaligned": len(analysis.gold_interventions) - len(gold_counted),
        "detected_interventions": detected,
        "intervention_recall": _ratio(detected, len(gold_counted)),
        "missed_interventions": len(missed),
        "false_interventions": len(false),
        "mistake_count": len(analysis.mistakes),
        "boundary_mistakes": sum(m.boundary for m in analysis.mistakes),
        "alignment": analysis.alignment,
        "missed_list": [{"time": analysis.units[i.unit].time, "text": i.text} for i in missed[:MAX_LISTED]],
        "false_list": [{"time": analysis.units[i.unit].time, "text": i.text} for i in false[:MAX_LISTED]],
        "mistakes": [{"time": m.time, "kind": m.kind, "boundary": m.boundary, "words": m.words, "gold": m.gold,
                      "output": m.output} for m in analysis.mistakes[:MAX_LISTED]],
    }
    denominator = 2 * c["tp"] + c["fp"] + c["fn"]
    return MetricResult(2 * c["tp"] / denominator if denominator else None, details)


# Report (review app): unit of the value and definition of each detail column.
UNIT = 'F1 of the audience words, on the words aligned between the gold and the output (harmonic mean of precision and recall)'
DETAIL_DOCS = {
    'precision': 'Aligned words the output gives to the audience that are audience in the gold. Unit: % of the aligned words marked audience in the output.',
    'recall': 'Aligned audience words of the gold the output also gives to the audience. Unit: % of the aligned audience words of the gold.',
    'missed_interventions': 'Gold interventions (runs of audience words) with less than half of their aligned words marked audience in the output. Unit: number of interventions.',
    'false_interventions': 'Output interventions with less than half of their aligned words audience in the gold (the Rav marked as audience). Unit: number of interventions.',
}

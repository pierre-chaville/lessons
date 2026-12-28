"""Metrics computation on the generations of a campaign (see README "Metrics").

Deterministic metrics are cheap: they are always re-computed, so a fixed metric applies to the
existing outputs without any new LLM call. LLM-judge metrics are scored by bench/judge.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from bench.dataset import LessonItem, format_transcript
from bench.db import BenchDB
from bench.metrics import get_metric_module


# Metrics allowed per task (tasks not listed: any metric). A multimodal transcription is scored in
# Hebrew script against corrected.md: the metrics of the transliterated correction (wer, wer_norm,
# wer_fold, cer, hebrew_term_accuracy) and those comparing with the input text (there is none) are
# not allowed.
TASK_METRICS = {
    "transcription": ("hebrew_identification", "hebrew_script_rate", "vocalized_rate", "wer_french", "wer_rendered",
                      "correction_judge", "chunk_integrity", "audience_detection", "audience_judge"),
    # The output is a list of ideas (bench/ideas.py), not a text.
    "ideas": ("idea_coverage", "idea_support", "idea_format", "judge_rubric"),
}

# Default options of a metric for a task, merged under the options of the campaign (which win).
# They are part of the options stored with the scores. Transcription: units by audio chunk (time
# alignment), a right word in Latin script is half an error (Hebrew must be in Hebrew script), the
# judge is told the text was transcribed from the audio.
_TIME = {"align": "time"}
TASK_METRIC_DEFAULTS = {
    "transcription": {
        "hebrew_identification": {**_TIME, "latin_weight": 0.5},
        "hebrew_script_rate": _TIME,
        "vocalized_rate": _TIME,
        "wer_french": _TIME,
        "wer_rendered": _TIME,
        "correction_judge": {**_TIME, "task": "transcription"},
        "audience_detection": _TIME,
        "audience_judge": _TIME,
    },
    # The judges are told that they read a list of extracted ideas.
    "ideas": {"idea_coverage": {"task": "ideas"}, "judge_rubric": {"task": "ideas"}},
}


def metric_specs(step: dict, task: Optional[str] = None) -> list[tuple[str, dict]]:
    """`[wer, {length_ratio: {min: 0.6}}]` -> [("wer", {}), ("length_ratio", {"min": 0.6})], with the
    defaults of the task (`task`, else the `task` key of the step; TASK_METRIC_DEFAULTS) under the
    options of the campaign."""
    defaults = TASK_METRIC_DEFAULTS.get(task or step.get("task") or "", {})
    specs = []
    for metric in step.get("metrics") or []:
        if isinstance(metric, dict) and len(metric) == 1:
            name, options = next(iter(metric.items()))
            name, options = str(name), options if isinstance(options, dict) else {}
        else:
            name, options = str(metric), {}
        specs.append((name, {**defaults.get(name, {}), **options}))
    return specs


def reference_text(task: str, item: LessonItem) -> Optional[str]:
    """Gold text the metrics of a task compare the output with."""
    if task in ("correction", "transcription"):
        return format_transcript(item.corrected or [])
    if task == "edition":
        return item.edited
    if task == "summary":
        return item.summary
    return None


REFERENCE_FILES = {"correction": "corrected.md", "transcription": "corrected.md", "edition": "edited.md", "summary": "summary.md"}


@dataclass
class ScoreSummary:
    generations: int = 0
    scores: int = 0
    not_implemented: set[str] = field(default_factory=set)
    no_reference: set[str] = field(default_factory=set)
    errors: dict[str, str] = field(default_factory=dict)  # step/metric -> first error

    def print(self) -> None:
        print(f"Scoring: {self.scores} scores on {self.generations} generations")
        if self.not_implemented:
            print(f"  not implemented yet (skipped): {', '.join(sorted(self.not_implemented))}")
        if self.no_reference:
            print(f"  no reference for: {', '.join(sorted(self.no_reference))}")
        for metric, error in self.errors.items():
            print(f"  ERROR {metric}: {error}")


def score_jobs(config: dict, jobs: list[Any], db: BenchDB) -> ScoreSummary:
    """Score the successful generation of every job (jobs planned by run.Planner)."""
    summary = ScoreSummary()
    for job in jobs:
        if job.cached_id is None:
            continue
        summary.generations += 1
        output = db.generation(job.cached_id)["output"]
        reference = reference_text(job.task, job.item)
        for name, options in metric_specs(config["steps"][job.step], job.task):
            try:
                module = get_metric_module(name)
            except KeyError:
                summary.not_implemented.add(name)
                continue
            if getattr(module, "JUDGE", False):
                continue
            if reference is None and getattr(module, "NEEDS_REFERENCE", True):
                summary.no_reference.add(f"{job.step}/{name}")
                continue
            try:
                result = module.compute(output, input_text=job.input_text, reference=reference, options=options)
            except Exception as exc:
                summary.errors.setdefault(f"{job.step}/{name}", f"{type(exc).__name__}: {exc}")
                continue
            db.upsert_score(job.cached_id, name, options, result.value, result.details)
            summary.scores += 1
    db.commit()
    return summary

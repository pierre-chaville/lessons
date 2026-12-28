"""chunk_integrity: share of the audio chunks of a multimodal transcription transcribed whole, with
nothing made up. Catches the failures of a chunk call that the word rates dilute over the lesson: a
chunk skipped (answered `NONE`, failed), cut short, translated or rewritten, a passage invented, a
repetition loop.

The output is split into units (option align, default `time`: one unit per audio chunk with the
gold segments whose middle falls in it, text.time_units; `segment` units when the output keeps the
segments of corrected.md; else the whole text). In each unit, the words of the gold and of the
output are aligned (Hebrew words without points nor inner vowel letters, Latin words folded, as
metrics/hebrew); a word is matched when the alignment keeps it as is:

- lost = gold words not matched / gold words
- extra = output words not matched / output words

A unit fails for one or more causes:
- `no_output`: gold words but no output (chunk without speech or failed)
- `no_gold`: output words where the gold has none (made-up passage, or words missing from the gold)
- `lost`: lost > max_lost (part of the chunk not transcribed)
- `extra`: extra > max_extra (inserted text); `lost` and `extra` together: rewritten or translated
- `loop`: a run of words repeated (an n-gram, n <= 10, repeated at least loop_repeats times in a
  row over at least loop_min_words words) more times than in the gold

A Hebrew word written in Latin script is not matched (the transcription must write Hebrew in
Hebrew script): a few per chunk, far from the thresholds.

Value = units without failure / units counted. Units with fewer than min_words words in both the
gold and the output are not counted. None when no unit is counted.

Options: align (default time), max_lost (default 0.3), max_extra (default 0.3), min_words (default
5), loop_repeats (default 3), loop_min_words (default 12).
"""

from __future__ import annotations

from typing import Optional

from rapidfuzz.distance import Levenshtein

from bench.dataset import _format_seconds
from bench.metrics import MetricResult
from bench.metrics.hebrew import _alignment_key, tokens
from bench.metrics.text import aligned_units, check_align_option

HIGHER_IS_BETTER = True
PERCENT = True
REPORT_DETAILS = {"failing": False, "lost_words": False, "extra_words": False}
PERCENT_DETAILS = {"lost_words", "extra_words"}
CAUSES = ("no_output", "no_gold", "lost", "extra", "loop")
MAX_NGRAM = 10
MAX_LISTED = 30
DEFAULTS = {"align": "time", "max_lost": 0.3, "max_extra": 0.3, "min_words": 5, "loop_repeats": 3,
            "loop_min_words": 12}


def check_options(options: dict) -> list[str]:
    problems = check_align_option(options, DEFAULTS["align"])
    for name in ("max_lost", "max_extra"):
        value = options.get(name, DEFAULTS[name])
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            problems.append(f"'{name}' must be a number between 0 and 1, got {value!r}")
    for name, minimum in (("min_words", 0), ("loop_repeats", 2), ("loop_min_words", 1)):
        value = options.get(name, DEFAULTS[name])
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            problems.append(f"'{name}' must be an integer >= {minimum}, got {value!r}")
    return problems


def _keys(text: str) -> list[str]:
    return [_alignment_key(t) for t in tokens(text)]


def matched_words(gold: list[str], output: list[str]) -> int:
    return sum(op.src_end - op.src_start for op in Levenshtein.opcodes(gold, output) if op.tag == "equal")


def _max_repeats(words: list[str], ngram: tuple[str, ...]) -> int:
    """Longest run of `ngram` repeated in a row in `words`."""
    n, best = len(ngram), 0
    for i in range(len(words) - n + 1):
        count = 0
        while tuple(words[i + count * n:i + (count + 1) * n]) == ngram:
            count += 1
        best = max(best, count)
    return best


def find_loop(output: list[str], gold: list[str], repeats: int, min_words: int) -> Optional[str]:
    """The first n-gram repeated in a row at least `repeats` times over at least `min_words` words
    in the output, and more times than in the gold: "<n-gram> ×<count>", else None."""
    for n in range(1, MAX_NGRAM + 1):
        for i in range(len(output) - n + 1):
            ngram = tuple(output[i:i + n])
            count = 1
            while tuple(output[i + count * n:i + (count + 1) * n]) == ngram:
                count += 1
            if count >= repeats and count * n >= min_words and count > _max_repeats(gold, ngram):
                return f"{' '.join(w[1:] for w in ngram)} ×{count}"
    return None


def compute(output: str, *, input_text: str = "", reference: str, options: Optional[dict] = None) -> MetricResult:
    options = {**DEFAULTS, **(options or {})}
    unit_list, alignment = aligned_units(reference, output, options["align"])
    counted = failing = 0
    gold_total = output_total = gold_matched_total = 0
    causes = {c: 0 for c in CAUSES}
    listed = []
    for unit in unit_list:
        gold, out = _keys(unit.texts[0]), _keys(unit.texts[1])
        matched = matched_words(gold, out)
        gold_total, output_total, gold_matched_total = gold_total + len(gold), output_total + len(out), \
            gold_matched_total + matched
        if max(len(gold), len(out)) < options["min_words"]:
            continue
        counted += 1
        lost = 1 - matched / len(gold) if gold else 0.0
        extra = 1 - matched / len(out) if out else 0.0
        found = []
        if not out:
            found.append("no_output")
        elif not gold:
            found.append("no_gold")
        else:
            if lost > options["max_lost"]:
                found.append("lost")
            if extra > options["max_extra"]:
                found.append("extra")
        loop = find_loop(out, gold, options["loop_repeats"], options["loop_min_words"])
        if loop:
            found.append("loop")
        if not found:
            continue
        failing += 1
        for cause in found:
            causes[cause] += 1
        if len(listed) < MAX_LISTED:
            time = (f"{_format_seconds(unit.start)} - {_format_seconds(unit.end)}"
                    if unit.start is not None and unit.end is not None else "whole text")
            listed.append({"start": unit.start, "end": unit.end, "time": time, "gold_words": len(gold),
                           "output_words": len(out), "lost": round(lost, 3), "extra": round(extra, 3),
                           "causes": found, **({"loop": loop} if loop else {})})
    details = {
        "units": len(unit_list),
        "counted": counted,
        "failing": failing,
        **causes,
        "lost_words": 1 - gold_matched_total / gold_total if gold_total else 0.0,
        "extra_words": 1 - gold_matched_total / output_total if output_total else 0.0,
        "alignment": alignment,
        "failing_units": listed,
    }
    return MetricResult((counted - failing) / counted if counted else None, details)


# Report (review app): unit of the value and definition of each detail column.
UNIT = '% of the audio chunks (units) transcribed whole: nothing lost, added or repeated beyond the thresholds'
DETAIL_DOCS = {
    'failing': 'Units that fail: no output, output without gold, too many words lost or added, repetition loop. Unit: number of units.',
    'lost_words': 'Gold words of the whole text not found as is in the output (matched in each unit). Unit: % of the gold words.',
    'extra_words': 'Output words of the whole text not found as is in the gold (matched in each unit). Unit: % of the output words.',
}

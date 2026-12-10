"""hebrew_identification (level A): share of the Hebrew words of corrected.md that the model
recognized. Replaces hebrew_term_accuracy for the transcripts corrected in Hebrew script.

Each Hebrew word of the gold is aligned, segment by segment, with its counterpart in the output
and gets a category (metrics/hebrew.py):

- exact: same word without points (פֶּסַח = פֶּסַח)
- spelling_variant: same glossary entry, or same skeleton when not both in the glossary (מִצְוֹת / מִצְווֹת)
- unvocalized: right word, but without vowel points (the transliteration needs them)
- form_variant: same stem, another ending (singular / plural: שִׁיעוּר / שִׁיעוּרִים): not identified
- prefix_variant: same word with a different prefix (עֹמֶר / הָעֹמֶר)
- latin_correct: written in Latin script, a right transliteration (Pessaḥ): glossary transliteration
  or same consonants
- latin_uncorrected: Latin word left as in the raw transcript (Amalek, Amara)
- wrong_word: another word
- missing: no counterpart

Value = (exact + spelling_variant + prefix_variant + latin_weight × latin_correct) / gold Hebrew
words, None when the gold has no Hebrew word.

Options:
- glossary (default true): use the glossary of the app DB (its size is stored in the details).
- latin_weight (0-1, default 1): credit of a right word written in Latin script. 1 for the
  correction (a transliteration is acceptable); the task `transcription` sets 0.5 (Hebrew must be in
  Hebrew script: a right transliteration is half an error), see score.TASK_METRIC_DEFAULTS.
- align (default segment): `time` for a multimodal transcription (text.time_units).
"""

from __future__ import annotations

from collections import Counter
from typing import Optional

from bench.metrics import MetricResult
from bench.metrics.hebrew import CATEGORIES, IDENTIFIED, analyze, check_glossary_option, he_key

HIGHER_IS_BETTER = True
PERCENT = True
REPORT_DETAILS = {"wrong_word": False, "missing": False, "latin_uncorrected": False}
PERCENT_DETAILS: set[str] = set()
TOP_ERRORS = 30


def check_options(options: dict) -> list[str]:
    problems = check_glossary_option(options)
    weight = options.get("latin_weight", 1)
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0 <= weight <= 1:
        problems.append(f"'latin_weight' must be a number between 0 and 1, got {weight!r}")
    return problems


def compute(output: str, *, input_text: str = "", reference: str, options: Optional[dict] = None) -> MetricResult:
    options = options or {}
    analysis = analyze(output, reference, input_text or "", bool(options.get("glossary", True)),
                       align=options.get("align", "segment"))
    terms = analysis.terms
    counts = Counter(t.category for t in terms)
    errors = Counter(f"{t.gold} → {t.output or '∅'} [{t.category}]" for t in terms if t.category != "exact")
    identified = sum(counts[c] for c in IDENTIFIED)
    latin_weight = float(options.get("latin_weight", 1))
    credited = identified - (1 - latin_weight) * counts["latin_correct"]
    details = {
        "terms": len(terms),
        "distinct_terms": len({he_key(t.gold) for t in terms}),
        "identified": identified,
        **{c: counts[c] for c in CATEGORIES},
        "exact_niqqud": sum(t.niqqud_differs for t in terms),  # exact words with other vowel points
        "glossary_entries": analysis.glossary_entries,
        "segment_aligned": analysis.segment_aligned,
        "alignment": analysis.alignment,
        "latin_weight": latin_weight,
        "top_differences": [f"{e} (×{n})" if n > 1 else e for e, n in errors.most_common(TOP_ERRORS)],
    }
    return MetricResult(credited / len(terms) if terms else None, details)


# Report (review app): unit of the value and definition of each detail column.
UNIT = '% of the Hebrew words of the gold identified (exact, spelling / prefix variant, right Latin transliteration × latin_weight)'
DETAIL_DOCS = {
    'wrong_word': 'Hebrew words of the gold replaced by another word (red). Unit: number of words.',
    'missing': 'Hebrew words of the gold with no counterpart in the output (red). Unit: number of words.',
    'latin_uncorrected': 'Hebrew words of the gold left in Latin script as in the raw transcription, not corrected (red). Unit: number of words.',
}

"""Who speaks each word: the audience analysis of audience_detection and audience_judge.

The transcription prompt wraps every voice other than the Rav in `<audience>...</audience>`; the
gold (corrected.md) does the same (a segment tagged `[audience]` by the ASR diarization counts as
wrapped whole). The other metrics drop the tags and score the words alone (text.strip_audience_tags).

Each text of a unit (text.aligned_units with keep_audience) becomes a list of words with a label,
audience or Rav. Tags not balanced, as the app display (frontend utils/transcriptText.ts): an
opening tag never closed runs to the end of the unit, a closing tag never opened starts at the
previous tag (or the start of the unit), a second opening tag is ignored.

The words of the gold and of the output are aligned as in chunk_integrity (Hebrew without points
nor inner vowel letters, Latin folded: hebrew._alignment_key); an aligned pair is two words kept as
is or replaced one by one. Only aligned pairs say anything about who speaks: words lost or added
are transcription errors, scored by the other metrics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

from rapidfuzz.distance import Levenshtein

from bench.dataset import _format_seconds
from bench.metrics.hebrew import _alignment_key, tokens
from bench.metrics.text import AUDIENCE_TAG_RE, Unit, aligned_units

MistakeKind = Literal["missed", "false"]
KIND_LABELS = {
    "missed": "audience words given to the Rav",
    "false": "words of the Rav marked as audience",
}
DETECTED_SHARE = 0.5  # an intervention is detected when at least half of its aligned words are


@dataclass(frozen=True)
class Word:
    text: str
    key: str  # alignment key
    audience: bool


def labeled_words(text: str) -> list[Word]:
    """Words of a unit text (audience tags kept) with who speaks them."""
    words: list[Word] = []
    inside = False
    since_tag = 0  # index of the first word after the last tag
    position = 0

    def add(piece: str) -> None:
        words.extend(Word(t.text, _alignment_key(t), inside) for t in tokens(piece))

    for match in AUDIENCE_TAG_RE.finditer(text):
        add(text[position:match.start()])
        position = match.end()
        closing = bool(match.group(1))
        if closing and not inside:  # closed, never opened: since the previous tag
            words[since_tag:] = [Word(w.text, w.key, True) for w in words[since_tag:]]
        inside = not closing  # a second opening tag changes nothing
        since_tag = len(words)
    add(text[position:])
    return words


def has_audience_tags(text: str) -> bool:
    return bool(AUDIENCE_TAG_RE.search(text or ""))


@dataclass
class Mistake:
    """A run of aligned words whose speaker differs: `missed` (the gold says audience, the output
    the Rav) or `false` (the reverse). `boundary`: next to words both say are audience (the
    intervention is detected, its limits are not)."""

    unit: int  # index in AudienceAnalysis.units
    kind: MistakeKind
    gold: str  # gold words of the run
    output: str  # output words of the run
    words: int  # aligned pairs of the run
    boundary: bool
    time: str  # "1m 00s - 2m 00s" or "whole text"


@dataclass
class Intervention:
    """A run of audience words in one text, with the share of its aligned words the other text
    also gives to the audience (None: no word aligned)."""

    unit: int
    text: str
    words: int
    aligned: int
    agreed: Optional[float]

    @property
    def detected(self) -> bool:
        return self.agreed is not None and self.agreed >= DETECTED_SHARE


@dataclass
class AudienceUnit:
    unit: Unit
    gold: list[Word]
    output: list[Word]
    pairs: list[tuple[Optional[int], Optional[int]]]  # (gold index, output index) in order

    @property
    def time(self) -> str:
        if self.unit.start is None or self.unit.end is None:
            return "whole text"
        return f"{_format_seconds(self.unit.start)} - {_format_seconds(self.unit.end)}"


@dataclass
class AudienceAnalysis:
    units: list[AudienceUnit]
    alignment: Optional[str]
    mistakes: list[Mistake] = field(default_factory=list)
    gold_interventions: list[Intervention] = field(default_factory=list)
    output_interventions: list[Intervention] = field(default_factory=list)

    def confusion(self) -> dict[str, int]:
        """Aligned word pairs: tp (both audience), fp (output only), fn (gold only), tn (both Rav)."""
        counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
        for unit in self.units:
            for g, o in unit.pairs:
                if g is None or o is None:
                    continue
                gold, out = unit.gold[g].audience, unit.output[o].audience
                counts["tp" if gold and out else "fn" if gold else "fp" if out else "tn"] += 1
        return counts


def _pairs(gold: list[Word], output: list[Word]) -> list[tuple[Optional[int], Optional[int]]]:
    pairs: list[tuple[Optional[int], Optional[int]]] = []
    for op in Levenshtein.opcodes([w.key for w in gold], [w.key for w in output]):
        n_gold, n_out = op.src_end - op.src_start, op.dest_end - op.dest_start
        if op.tag in ("equal", "replace"):
            common = min(n_gold, n_out)
            pairs += [(op.src_start + k, op.dest_start + k) for k in range(common)]
            pairs += [(op.src_start + k, None) for k in range(common, n_gold)]
            pairs += [(None, op.dest_start + k) for k in range(common, n_out)]
        elif op.tag == "delete":
            pairs += [(op.src_start + k, None) for k in range(n_gold)]
        else:
            pairs += [(None, op.dest_start + k) for k in range(n_out)]
    return pairs


def _labels(unit: AudienceUnit, pair: tuple[Optional[int], Optional[int]]) -> Optional[tuple[bool, bool]]:
    g, o = pair
    if g is None or o is None:
        return None
    return unit.gold[g].audience, unit.output[o].audience


def _span(words: list[Word], indices: list[int]) -> str:
    return " ".join(w.text for w in words[min(indices):max(indices) + 1]) if indices else ""


def _mistakes(index: int, unit: AudienceUnit) -> list[Mistake]:
    found: list[Mistake] = []
    labels = [_labels(unit, p) for p in unit.pairs]
    run: list[int] = []  # positions in unit.pairs of the current run

    def close() -> None:
        if not run:
            return
        kind: MistakeKind = "missed" if labels[run[0]][0] else "false"
        before = next((labels[p] for p in range(run[0] - 1, -1, -1) if labels[p] and labels[p][0] == labels[p][1]),
                      None)
        after = next((labels[p] for p in range(run[-1] + 1, len(labels)) if labels[p] and labels[p][0] == labels[p][1]),
                     None)
        boundary = (before is not None and before[0]) or (after is not None and after[0])
        gold = [unit.pairs[p][0] for p in range(run[0], run[-1] + 1) if unit.pairs[p][0] is not None]
        out = [unit.pairs[p][1] for p in range(run[0], run[-1] + 1) if unit.pairs[p][1] is not None]
        found.append(Mistake(index, kind, _span(unit.gold, gold), _span(unit.output, out), len(run), bool(boundary),
                             unit.time))
        run.clear()

    for position, label in enumerate(labels):
        if label is None:  # a word lost or added: neither ends nor starts a run
            continue
        if label[0] == label[1]:
            close()
            continue
        if run and labels[run[0]] != label:
            close()
        run.append(position)
    close()
    return found


def _interventions(index: int, unit: AudienceUnit, side: int) -> list[Intervention]:
    """Runs of audience words of the gold (side 0) or of the output (side 1)."""
    words = unit.gold if side == 0 else unit.output
    partner = {p[side]: p[1 - side] for p in unit.pairs if p[side] is not None}
    other = unit.output if side == 0 else unit.gold
    found, start = [], None
    for i in range(len(words) + 1):
        inside = i < len(words) and words[i].audience
        if inside and start is None:
            start = i
        elif not inside and start is not None:
            aligned = [partner[k] for k in range(start, i) if partner.get(k) is not None]
            agreed = sum(other[k].audience for k in aligned) / len(aligned) if aligned else None
            found.append(Intervention(index, " ".join(w.text for w in words[start:i]), i - start, len(aligned), agreed))
            start = None
    return found


def analyze_audience(output: str, reference: str, align: str = "time") -> AudienceAnalysis:
    unit_list, alignment = aligned_units(reference, output, align, keep_audience=True)
    analysis = AudienceAnalysis([], alignment)
    for index, unit in enumerate(unit_list):
        gold, out = labeled_words(unit.texts[0]), labeled_words(unit.texts[1])
        audience_unit = AudienceUnit(unit, gold, out, _pairs(gold, out))
        analysis.units.append(audience_unit)
        analysis.mistakes += _mistakes(index, audience_unit)
        analysis.gold_interventions += _interventions(index, audience_unit, 0)
        analysis.output_interventions += _interventions(index, audience_unit, 1)
    return analysis

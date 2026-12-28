"""Text helpers shared by the correction metrics: normalization, tokenization, alignment."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from rapidfuzz.distance import Levenshtein

from bench.dataset import Segment, parse_transcript

_APOSTROPHES = str.maketrans({c: "'" for c in "’‘ʼ`´ʹ′"})
_HYPHENS = str.maketrans({c: "-" for c in "‐‑"})
_SPEAKER_TAG_RE = re.compile(r"^\[[^\]]*\]\s*")
# Doubt tags of the transcripts: `<d alt="..." i="...">chosen value</d>` (a quoted attribute may contain ">").
DOUBT_OPEN = r'<d\b(?:[^>"]|"[^"]*")*>'
DOUBT_CLOSE = r"</d\s*>"
_DOUBT_TAG_RE = re.compile(f"{DOUBT_OPEN}|{DOUBT_CLOSE}")
# Audience tags of a multimodal transcription: `<audience>words of a voice other than the Rav</audience>`.
AUDIENCE_TAG_RE = re.compile(r"<(/?)audience\s*>", re.IGNORECASE)
AUDIENCE_SPEAKER = "audience"  # speaker tag `[audience]` of a whole segment (ASR diarization)


def strip_speaker_tag(text: str) -> str:
    return _SPEAKER_TAG_RE.sub("", text)


def strip_doubt_tags(text: str) -> str:
    """`du <d i="Shurim" alt="...">שִׁיעוּר</d>` -> `du שִׁיעוּר`: only the value chosen by the model is kept,
    so neither the tags nor their alternatives are compared."""
    return _DOUBT_TAG_RE.sub("", text)


def _tag_space(match: re.Match) -> str:
    """A tag between two letters separates two words (`fin<audience>Oui`): a space, else nothing."""
    text, start, end = match.string, match.start(), match.end()
    glued = 0 < start and end < len(text) and text[start - 1].isalnum() and text[end].isalnum()
    return " " if glued else ""


def strip_audience_tags(text: str) -> str:
    """`Donc <audience>Oui, je crois.</audience> C'est ça` -> `Donc Oui, je crois. C'est ça`: the words
    of the audience are kept and scored as the others, the tags are not (metrics/audience.py
    scores who speaks)."""
    return AUDIENCE_TAG_RE.sub(_tag_space, text)


def audience_speaker_to_tags(text: str) -> str:
    """`[audience] Merci.` (a whole segment of another voice) -> `<audience>Merci.</audience>`; other
    speaker tags removed."""
    speaker = _SPEAKER_TAG_RE.match(text)
    if speaker is None:
        return text
    rest = text[speaker.end():]
    if speaker.group().strip()[1:-1].strip().lower() == AUDIENCE_SPEAKER and rest.strip():
        return f"<audience>{rest}</audience>"
    return rest


def segment_text(text: str, keep_audience: bool = False) -> str:
    """Text of a segment as compared by the correction metrics: doubt tags, audience tags and
    speaker tag removed. keep_audience: the audience tags are kept, a speaker tag `[audience]`
    becomes audience tags around the segment."""
    if keep_audience:
        return audience_speaker_to_tags(strip_doubt_tags(text))
    return strip_speaker_tag(strip_audience_tags(strip_doubt_tags(text)))


def segment_texts(text: str, keep_audience: bool = False) -> tuple[list[str], Optional[list[Segment]]]:
    """Texts to compare: the segment texts of a `- [start - end] text` transcript (speaker tags
    such as `[audience]`, audience tags and doubt tags removed), else the whole text (doubt and
    audience tags removed). keep_audience: see segment_text. Returns (texts, segments or None)."""
    segments, _ = parse_transcript(text)
    if not segments:
        whole = strip_doubt_tags(text)
        return [whole if keep_audience else strip_audience_tags(whole)], None
    return [segment_text(s.text, keep_audience) for s in segments], segments


def tokenize(text: str, strict: bool = False, lowercase: bool = True) -> list[str]:
    """Words of a text.

    Default: lowercase, apostrophes unified, punctuation removed; apostrophes and hyphens inside
    words are kept (`l'a`, `ha-nahar`, `'hazal`), Hebrew letters keep their vowel points.
    lowercase=False: same, but case counts.
    strict=True: raw whitespace split (case and punctuation count).
    """
    text = unicodedata.normalize("NFC", text)
    if strict:
        return text.split()
    if lowercase:
        text = text.casefold()
    text = text.translate(_APOSTROPHES).translate(_HYPHENS)
    kept = "".join(
        c if c.isalnum() or c in "'-" or unicodedata.category(c).startswith("M") else " " for c in text
    )
    tokens = []
    for token in kept.split():
        token = token.strip("-").rstrip("'")
        if any(c.isalnum() for c in token):
            tokens.append(token)
    return tokens


def normalize(text: str, strict: bool = False) -> str:
    return " ".join(tokenize(text, strict))


def strip_accents(word: str) -> str:
    """Sinaï -> Sinai, מִשְׁכָּן -> משכן (combining marks removed)."""
    decomposed = unicodedata.normalize("NFD", word)
    return unicodedata.normalize("NFC", "".join(c for c in decomposed if unicodedata.category(c) != "Mn"))


def norm_word(token: str) -> str:
    """Token of `tokenize` (lowercase, no punctuation) without accents, inner apostrophes and hyphens:
    ha-Nahar = HaNahar, Sinaï = Sinai."""
    return strip_accents(token).replace("'", "").replace("-", "")


def fold_word(token: str) -> str:
    """norm_word + `fold`: transliteration variants are equal (Parashah = parasha)."""
    return fold(norm_word(token))


WORD_LEVELS = {"norm": norm_word, "fold": fold_word}


def words_at_level(text: str, level: Optional[str] = None, strict: bool = False) -> list[str]:
    """Words of `text` for the WER variants: tokenize (level None), then norm_word or fold_word."""
    tokens = tokenize(text, strict)
    if level is None:
        return tokens
    transform = WORD_LEVELS[level]
    return [w for w in (transform(t) for t in tokens) if w]


def plain_text(text: str) -> str:
    """Text of a transcript (segments joined, timestamps and speaker tags removed) or of a markdown text."""
    return " ".join(segment_texts(text)[0])


def count_words(text: str) -> int:
    """Words of a transcript or a markdown text (markdown symbols and punctuation are not words)."""
    return len(tokenize(plain_text(text)))


def contains_words(haystack: list[str], needle: list[str]) -> bool:
    """True if the word sequence `needle` appears in `haystack` (tokens never contain spaces)."""
    return bool(needle) and f" {' '.join(needle)} " in f" {' '.join(haystack)} "


@dataclass
class Unit:
    """Aligned piece of text: a segment when the transcripts keep the same segments, a time span
    (`time_units`) when they do not, else the whole text."""

    index: int
    start: Optional[int]  # seconds, None for the whole text
    texts: tuple[str, ...]  # one text per compared document
    end: Optional[int] = None  # seconds (time units, and segments of `aligned_units`)
    gold_indices: tuple[int, ...] = ()  # indices of the segments of the first document in the unit


def same_segments(*segment_lists: Optional[list[Segment]]) -> bool:
    if any(s is None for s in segment_lists):
        return False
    first = [(s.start, s.end) for s in segment_lists[0]]
    return all([(s.start, s.end) for s in other] == first for other in segment_lists[1:])


def units(*documents: str, by_segment: bool = True, keep_audience: bool = False) -> tuple[list[Unit], bool]:
    """Split documents into aligned units. Returns (units, segment_aligned)."""
    parsed = [segment_texts(d, keep_audience) for d in documents]
    if by_segment and same_segments(*(segments for _, segments in parsed)):
        segments = parsed[0][1]
        return [
            Unit(i, segments[i].start, tuple(texts[i] for texts, _ in parsed)) for i in range(len(segments))
        ], True
    return [Unit(0, None, tuple(" ".join(texts) for texts, _ in parsed))], False


ALIGNMENTS = ("segment", "time")


def check_align_option(options: dict, default: str = "segment") -> list[str]:
    value = options.get("align", default)
    return [] if value in ALIGNMENTS else [f"'align' must be one of {list(ALIGNMENTS)}, got {value!r}"]


def _midpoint(segment: Segment) -> float:
    return (segment.start + segment.end) / 2


def time_units(reference: str, output: str, keep_audience: bool = False) -> Optional[list[Unit]]:
    """Units of an output whose segments are not those of the reference (a multimodal transcription:
    one segment per audio chunk): one unit per output segment, holding the reference segments whose
    middle falls in it; reference segments outside every output segment (a chunk without speech, a
    failed chunk) are grouped, consecutive ones together, in units with an empty output. Units in
    time order; texts = (reference, output); start / end of the output segment, or of the reference
    segments for an empty output. None when either text is not a transcript."""
    gold_texts, gold_segments = segment_texts(reference, keep_audience)
    out_texts, out_segments = segment_texts(output, keep_audience)
    if gold_segments is None or out_segments is None:
        return None
    order = sorted(range(len(out_segments)), key=lambda i: (out_segments[i].start, out_segments[i].end))

    def chunk_of(segment: Segment) -> Optional[int]:
        middle = _midpoint(segment)
        for i in order:
            chunk = out_segments[i]
            if chunk.start <= middle < chunk.end:
                return i
        return None

    members: dict[int, list[int]] = {i: [] for i in order}
    gaps: list[list[int]] = []  # runs of consecutive reference segments outside every output segment
    previous_in_gap = False
    for g, segment in enumerate(gold_segments):
        chunk = chunk_of(segment)
        if chunk is None:
            if previous_in_gap:
                gaps[-1].append(g)
            else:
                gaps.append([g])
            previous_in_gap = True
        else:
            members[chunk].append(g)
            previous_in_gap = False

    spans: list[tuple[float, int, int, str, str, tuple[int, ...]]] = []
    for i in order:
        chunk = out_segments[i]
        indices = tuple(members[i])
        spans.append((chunk.start, chunk.start, chunk.end, " ".join(gold_texts[g] for g in indices), out_texts[i],
                      indices))
    for gap in gaps:
        first, end = gold_segments[gap[0]], gold_segments[gap[-1]]
        spans.append((_midpoint(first), first.start, end.end, " ".join(gold_texts[g] for g in gap), "", tuple(gap)))
    spans.sort(key=lambda s: s[0])
    return [Unit(k, start, (gold_text, out_text), end, indices)
            for k, (_, start, end, gold_text, out_text, indices) in enumerate(spans)]


def aligned_units(reference: str, output: str, align: str = "segment",
                  keep_audience: bool = False) -> tuple[list[Unit], Optional[str]]:
    """Units of an output compared with its reference: by segment when the output keeps the
    segments of the reference, else by time when `align` is "time" and both are transcripts, else
    the whole text. Returns (units, alignment): "segment", "time" or None (whole text).
    keep_audience: the audience tags are kept (segment_text)."""
    segment_units, aligned = units(reference, output, keep_audience=keep_audience)
    if aligned:
        segments = segment_texts(reference)[1] or []
        for unit in segment_units:
            unit.end, unit.gold_indices = segments[unit.index].end, (unit.index,)
        return segment_units, "segment"
    if align == "time":
        found = time_units(reference, output, keep_audience)
        if found is not None:
            return found, "time"
    return segment_units, None


@dataclass
class ErrorCounts:
    substitutions: int = 0
    deletions: int = 0
    insertions: int = 0
    ref_length: int = 0
    hyp_length: int = 0

    @property
    def errors(self) -> int:
        return self.substitutions + self.deletions + self.insertions

    def __iadd__(self, other: "ErrorCounts") -> "ErrorCounts":
        self.substitutions += other.substitutions
        self.deletions += other.deletions
        self.insertions += other.insertions
        self.ref_length += other.ref_length
        self.hyp_length += other.hyp_length
        return self

    def rate(self) -> Optional[float]:
        """errors / reference length; None when the reference is empty."""
        return self.errors / self.ref_length if self.ref_length else None


def error_counts(ref, hyp) -> ErrorCounts:
    """Minimal edit operations from ref to hyp (sequences of words or a string of characters)."""
    counts = ErrorCounts(ref_length=len(ref), hyp_length=len(hyp))
    for op in Levenshtein.editops(ref, hyp):
        if op.tag == "replace":
            counts.substitutions += 1
        elif op.tag == "delete":
            counts.deletions += 1
        else:
            counts.insertions += 1
    return counts


@dataclass(frozen=True)
class Edit:
    """Replacement of source[start:end] by `target` (start == end for an insertion)."""

    start: int
    end: int
    target: tuple[str, ...]


def edits(source: list[str], target: list[str]) -> list[Edit]:
    """Word diff source -> target: adjacent non-equal operations are merged into one edit."""
    result: list[Edit] = []
    current: Optional[list] = None  # [start, end, dest_start, dest_end]
    for op in Levenshtein.opcodes(source, target):
        if op.tag == "equal":
            if current:
                result.append(Edit(current[0], current[1], tuple(target[current[2] : current[3]])))
                current = None
        elif current is None:
            current = [op.src_start, op.src_end, op.dest_start, op.dest_end]
        else:
            current[1], current[3] = op.src_end, op.dest_end
    if current:
        result.append(Edit(current[0], current[1], tuple(target[current[2] : current[3]])))
    return result


def unchanged_positions(source: list[str], target: list[str]) -> set[int]:
    """Indices of the source words kept as is in target."""
    kept: set[int] = set()
    for op in Levenshtein.opcodes(source, target):
        if op.tag == "equal":
            kept.update(range(op.src_start, op.src_end))
    return kept


# Scholarly transliteration letters without a plain equivalent after accent removal (ḥ, ṭ, ḳ... lose
# their dot below with the accents): š = sh, ṣ = ts; ʿ ʾ (ayin, alef) and quote-like marks are removed.
_SCHOLARLY = str.maketrans({"š": "sh", "ṣ": "ts", "ʿ": "", "ʾ": "", "ʻ": "", "ʼ": "", "‘": "", "’": "", "´": ""})


def fold(word: str) -> str:
    """ replaces transliterated words by their original form """
    w = unicodedata.normalize("NFD", unicodedata.normalize("NFC", word).lower().translate(_SCHOLARLY))
    w = "".join(c for c in w if unicodedata.category(c) != "Mn")   # accents : Sinaï -> sinai, Pessaḥ -> pessah
    w = re.sub(r"['`\-]", "", w)                                      # 'Omer, ha-Lou'hoth
    for a, b in [("tz", "ts"), ("th", "t"), ("sh", "ch"), ("q", "k"), ("ou", "u"),
                 ("ei", "e"), ("ph", "f"), ("ck", "k"), 
                 ("ss", "s"), ("nn", "n"), ("yy", "y"), ("tt", "t"), ("rr", "r"), ("ll", "l"), ("mm", "m"), ("pp", "p"), ("kk", "k"),
                 ("bb", "b"), ("dd", "d"), ("gg", "g"), ("cc", "c"), ("zz", "z")]:
        w = w.replace(a, b)
    for a, b in [("1", "un"), ("2", "deux"), ("3", "trois"), ("4", "quatre"), ("5", "cinq"), ("6", "six"), ("7", "sept"), ("8", "huit"), ("9", "neuf"), ("0", "zero"),
                 ("10", "dix"), ("20", "vingt"), ("30", "trente"), ("40", "quarante"), ("50", "cinquante"), 
                 ("100", "cent"), ("1000", "mille")]:
        if w == a:
            w = b

    w = re.sub(r"(.)\1+", r"\1", w)                                   # Assereth -> asereth
    w = re.sub(r"(?<=[aeiouy])h$", "", w)                             # Moshéh, Marah -> moshe, mara
    return w
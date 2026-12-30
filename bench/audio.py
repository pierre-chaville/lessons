"""Audio of the bench lessons (input of the transcription step, see README "Transcription").

A lesson folder holds one `audio.<ext>` file: the extract itself, or the whole lesson. Only
`[0, item.audio_end]` is used (dataset.py sets `audio_end`). A file longer than that is cut with
ffmpeg, re-encoded as the app encodes its chunks, and the cut is cached in `results/audio/`.

ffmpeg comes from the app (`app.services.transcription.multimodal_transcribe.ffmpeg_executable`); app modules are
imported lazily, as in steps.py.
"""

from __future__ import annotations

import functools
import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from bench.dataset import BENCH_DIR, LessonItem, _format_seconds

AUDIO_CACHE_DIR = BENCH_DIR / "results" / "audio"
# Cut when the file is longer than audio_end by more than this.
CUT_TOLERANCE_S = 2.0
# The audio may end this much before the last gold segment (timestamps are whole seconds).
SHORT_TOLERANCE_S = 1.0
# Bump when the encoding of the cut changes: old cuts are then ignored.
CUT_FORMAT_VERSION = "v1"

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_HASH_BLOCK = 1 << 20


class AudioError(Exception):
    """The audio of a lesson is missing, unreadable or too short."""


@dataclass(frozen=True)
class PreparedAudio:
    path: Path  # file to transcribe: the source, or its cut in the cache
    source_sha256: str
    audio_end: float  # seconds actually used
    source_duration: float
    cut: bool


def audio_input_key(item: LessonItem) -> str:
    """Identity of the audio input of `item` for the generation cache key: content of the source
    file + span. Replaces the hash of the input text (run.Job.input_key)."""
    if item.audio_path is None or item.audio_end is None:
        raise AudioError(f"{item.id}: no audio file or no audio span (run --check)")
    return f"audio:{file_sha256(item.audio_path)}:{item.audio_end:.2f}"


def ffmpeg() -> str:
    from app.services.transcription.multimodal_transcribe import MultimodalTranscriptionError, ffmpeg_executable

    try:
        return ffmpeg_executable()
    except MultimodalTranscriptionError as exc:
        raise AudioError(str(exc)) from exc


def file_sha256(path: Path) -> str:
    """sha256 of the file content, cached per (path, size, modification time): the planner and
    the review app ask for it often, and lesson audio files weigh tens of MB."""
    stat = path.stat()
    return _cached_sha256(str(path.resolve()), stat.st_size, stat.st_mtime_ns)


@functools.lru_cache(maxsize=256)
def _cached_sha256(path: str, size: int, mtime_ns: int) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(_HASH_BLOCK):
            digest.update(block)
    return digest.hexdigest()


def audio_duration(path: Path) -> float:
    """Duration in seconds, read from the file header by ffmpeg (no decoding)."""
    result = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", str(path)],
                            capture_output=True, text=True, errors="replace")
    # Without an output file ffmpeg exits with an error: only the header matters.
    match = _DURATION_RE.search(result.stderr)
    if not match:
        tail = "\n".join(result.stderr.strip().splitlines()[-3:])
        raise AudioError(f"cannot read the duration of {path.name}: {tail}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _gold_end(item: LessonItem) -> Optional[int]:
    return max((s.end for s in item.corrected), default=None) if item.corrected else None


def validate_audio(item: LessonItem) -> None:
    """--check: add an issue to `item` when its audio is unreadable or shorter than the gold.
    Lessons without audio are left alone (dataset.py reports a missing required audio)."""
    if item.audio_path is None or item.audio_end is None:
        return
    name = item.audio_path.name
    try:
        duration = audio_duration(item.audio_path)
    except AudioError as exc:
        item.error(str(exc), name)
        return
    gold_end = _gold_end(item)
    if gold_end is not None and duration < gold_end - SHORT_TOLERANCE_S:
        item.error(f"audio lasts {_format_seconds(int(duration))}, shorter than corrected.md "
                   f"({_format_seconds(gold_end)})", name)
    elif duration < item.audio_end - CUT_TOLERANCE_S:
        item.warn(f"audio lasts {_format_seconds(int(duration))}, less than audio_end "
                  f"({item.audio_end:g} s): the whole file is used", name)


def _cut(source: Path, audio_end: float, target: Path) -> None:
    """Encode [0, audio_end] of `source` into `target` (atomic: temporary file then rename)."""
    from app.services.transcription.multimodal_transcribe import CHUNK_AUDIO_ARGS

    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.stem + ".partial" + target.suffix)
    command = [ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", str(source),
               "-t", f"{audio_end:.3f}", *CHUNK_AUDIO_ARGS, str(partial)]
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        partial.unlink(missing_ok=True)
        tail = "\n".join(result.stderr.strip().splitlines()[-3:])
        raise AudioError(f"ffmpeg could not cut {source.name} ({result.returncode}): {tail}")
    os.replace(partial, target)


def prepare_audio(item: LessonItem, cache_dir: Path = AUDIO_CACHE_DIR) -> PreparedAudio:
    """Audio file to transcribe for `item`: the source when it fits [0, audio_end], else its cut
    (made once, then reused while the source content and audio_end are the same)."""
    if item.audio_path is None or item.audio_end is None:
        raise AudioError(f"{item.id}: no audio file or no audio span (run --check)")
    source = item.audio_path
    duration = audio_duration(source)
    gold_end = _gold_end(item)
    if gold_end is not None and duration < gold_end - SHORT_TOLERANCE_S:
        raise AudioError(f"{item.id}: {source.name} lasts {_format_seconds(int(duration))}, "
                         f"shorter than corrected.md ({_format_seconds(gold_end)})")
    sha256 = file_sha256(source)
    if duration <= item.audio_end + CUT_TOLERANCE_S:
        return PreparedAudio(source, sha256, min(duration, item.audio_end), duration, cut=False)

    target = cache_dir / f"{sha256[:16]}_{item.audio_end:.2f}_{CUT_FORMAT_VERSION}.mp3"
    if not target.is_file():
        _cut(source, item.audio_end, target)
    return PreparedAudio(target, sha256, item.audio_end, duration, cut=True)

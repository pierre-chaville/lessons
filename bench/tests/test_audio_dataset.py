"""Transcription step, phase 1: audio file of the lesson folders (dataset.py) and its
validation / cut (audio.py)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from bench import audio
from bench.dataset import (
    AUDIO_END_MARGIN_S, LessonItem, describe, load_lesson, needs_audio, required_files,
)

HAS_FFMPEG = shutil.which("ffmpeg") is not None or bool(os.environ.get("FFMPEG_BINARY"))
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")

CORRECTED = "- [0s - 4s] Alors on commence\n- [4s - 9s] le verset dit תְּשׁוּבָה\n"
META = "lesson: Test\nlesson_id: abc\n"
TRANSCRIPTION = {"transcription"}


def make_lesson(root: Path, *, meta: str = META, audio: tuple[str, ...] = ("audio.mp3",),
                audio_bytes: bytes = b"fake", name: str = "Lesson-MMO") -> Path:
    folder = root / name
    folder.mkdir()
    (folder / "meta.yaml").write_text(meta, encoding="utf-8")
    (folder / "corrected.md").write_text(CORRECTED, encoding="utf-8")
    for file_name in audio:
        (folder / file_name).write_bytes(audio_bytes)
    return folder


def errors(item: LessonItem) -> list[str]:
    return [i.message for i in item.issues if i.level == "error"]


def make_tone(path: Path, seconds: float) -> None:
    subprocess.run(
        [audio.ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", f"sine=frequency=440:sample_rate=16000:duration={seconds}",
         "-c:a", "libmp3lame", "-b:a", "32k", str(path)],
        check=True,
    )


# ── dataset.py ────────────────────────────────────────────────────────────────


def test_required_files_and_audio_per_kind() -> None:
    assert required_files("extracts", TRANSCRIPTION) == ("meta.yaml", "corrected.md")
    assert required_files("full", TRANSCRIPTION) == ("meta.yaml", "corrected.md")
    assert needs_audio("extracts", TRANSCRIPTION) and needs_audio("full", TRANSCRIPTION)
    assert not needs_audio("extracts", {"correction", "edition"})
    assert not needs_audio("extracts", None)


def test_audio_found_with_default_span(tmp_path: Path) -> None:
    item = load_lesson(make_lesson(tmp_path), "extracts", TRANSCRIPTION)
    assert errors(item) == []
    assert item.audio_path == tmp_path / "Lesson-MMO" / "audio.mp3"
    assert item.audio_end == 9 + AUDIO_END_MARGIN_S  # end of the last gold segment + margin
    assert "audio.mp3 [0 - 10s]" in describe(item)
    assert not any("unexpected file" in i.message for i in item.issues)


def test_other_extensions_accepted(tmp_path: Path) -> None:
    item = load_lesson(make_lesson(tmp_path, audio=("audio.M4A",)), "full", TRANSCRIPTION)
    assert errors(item) == [] and item.audio_path.name == "audio.M4A"


def test_missing_audio_is_an_error_only_for_transcription(tmp_path: Path) -> None:
    folder = make_lesson(tmp_path, audio=())
    assert any("missing audio file" in m for m in errors(load_lesson(folder, "extracts", TRANSCRIPTION)))
    assert not any("audio" in m for m in errors(load_lesson(folder, "extracts", {"edition"})))


def test_several_audio_files_rejected(tmp_path: Path) -> None:
    item = load_lesson(make_lesson(tmp_path, audio=("audio.mp3", "audio.wav")), "extracts", TRANSCRIPTION)
    assert any("several audio files" in m for m in errors(item))
    assert item.audio_path is None


def test_empty_audio_rejected(tmp_path: Path) -> None:
    item = load_lesson(make_lesson(tmp_path, audio_bytes=b""), "extracts", TRANSCRIPTION)
    assert "empty file" in errors(item) and item.audio_path is None


def test_audio_end_from_meta(tmp_path: Path) -> None:
    item = load_lesson(make_lesson(tmp_path, meta=META + "audio_end: 12.5\n"), "extracts", TRANSCRIPTION)
    assert errors(item) == [] and item.audio_end == 12.5


@pytest.mark.parametrize("value, message", [
    ("5", "before the end of corrected.md"),
    ("-3", "positive number"),
    ("'10s'", "positive number"),
])
def test_invalid_audio_end(tmp_path: Path, value: str, message: str) -> None:
    item = load_lesson(make_lesson(tmp_path, meta=META + f"audio_end: {value}\n"), "extracts", TRANSCRIPTION)
    assert any(message in m for m in errors(item))


# ── audio.py (real ffmpeg) ────────────────────────────────────────────────────


def lesson_with_tone(tmp_path: Path, seconds: float, meta: str = META) -> LessonItem:
    folder = make_lesson(tmp_path, meta=meta, audio=())
    make_tone(folder / "audio.mp3", seconds)
    return load_lesson(folder, "extracts", TRANSCRIPTION)


@needs_ffmpeg
def test_validate_audio_too_short(tmp_path: Path) -> None:
    item = lesson_with_tone(tmp_path, 5)  # gold ends at 9 s
    audio.validate_audio(item)
    assert any("shorter than corrected.md" in m for m in errors(item))
    with pytest.raises(audio.AudioError, match="shorter than corrected.md"):
        audio.prepare_audio(item, tmp_path / "cache")


@needs_ffmpeg
def test_audio_fitting_the_span_is_used_as_is(tmp_path: Path) -> None:
    item = lesson_with_tone(tmp_path, 9.5)  # audio_end = 10 s
    audio.validate_audio(item)
    assert item.issues == []

    prepared = audio.prepare_audio(item, tmp_path / "cache")
    assert not prepared.cut and prepared.path == item.audio_path
    assert prepared.audio_end == pytest.approx(9.5, abs=0.1)  # min(duration, audio_end)
    assert prepared.source_sha256 == audio.file_sha256(item.audio_path)
    assert not (tmp_path / "cache").exists()


@needs_ffmpeg
def test_whole_lesson_is_cut_and_cached(tmp_path: Path) -> None:
    item = lesson_with_tone(tmp_path, 40)  # whole lesson in an extract folder
    audio.validate_audio(item)
    assert item.issues == []  # longer than needed is fine
    cache = tmp_path / "cache"

    prepared = audio.prepare_audio(item, cache)
    assert prepared.cut and prepared.path.parent == cache
    assert prepared.source_duration == pytest.approx(40, abs=0.2)
    assert audio.audio_duration(prepared.path) == pytest.approx(10, abs=0.2)
    assert list(cache.glob("*.partial*")) == []

    mtime = prepared.path.stat().st_mtime_ns
    again = audio.prepare_audio(item, cache)
    assert again == prepared and again.path.stat().st_mtime_ns == mtime  # reused, not re-encoded


@needs_ffmpeg
def test_cache_key_follows_content_and_span(tmp_path: Path) -> None:
    item = lesson_with_tone(tmp_path, 40)
    cache = tmp_path / "cache"
    base, base_key = audio.prepare_audio(item, cache), audio.audio_input_key(item)
    assert audio.audio_input_key(item) == base_key  # stable

    item.audio_end = 20.0
    longer = audio.prepare_audio(item, cache)
    assert audio.audio_input_key(item) != base_key and longer.path != base.path

    make_tone(item.audio_path, 41)  # file replaced: new content (new size / mtime: hash recomputed)
    item.audio_end = 10.0
    replaced = audio.prepare_audio(item, cache)
    assert replaced.source_sha256 != base.source_sha256 and replaced.path != base.path
    assert audio.audio_input_key(item) != base_key


def test_missing_ffmpeg_is_reported(tmp_path: Path, monkeypatch) -> None:
    def no_ffmpeg() -> str:
        raise audio.AudioError("ffmpeg is required")

    monkeypatch.setattr(audio, "ffmpeg", no_ffmpeg)
    item = load_lesson(make_lesson(tmp_path), "extracts", TRANSCRIPTION)
    audio.validate_audio(item)
    assert "ffmpeg is required" in errors(item)


def test_segments_compared_only_for_correction(tmp_path):
    folder = make_lesson(tmp_path)
    (folder / "initial.md").write_text(CORRECTED, encoding="utf-8")
    (folder / "corrected.md").write_text("- [0s - 60s] tout le chunk\n", encoding="utf-8")
    mismatch = lambda item: [m for m in errors(item) if "initial.md" in m]
    assert not mismatch(load_lesson(folder, "extracts", TRANSCRIPTION))
    assert mismatch(load_lesson(folder, "extracts", {"correction"}))
    assert mismatch(load_lesson(folder, "extracts", TRANSCRIPTION | {"correction"}))
    assert mismatch(load_lesson(folder, "extracts"))

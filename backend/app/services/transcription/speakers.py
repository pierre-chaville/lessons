"""Speakers: CRUD, display order and voice samples.

A voice sample is re-encoded on upload into the audio format sent to
multimodal models for transcription chunks (mono 64 kbit/s MP3), then stored
in the database: a few seconds weigh a few tens of KB, and the transcription
can attach the bytes to a model call as is, base64-encoded.
"""

import logging
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import defer
from sqlmodel import Session, select

from app.models import Speaker
from app.schemas.speaker import SpeakerResponse
from app.services.transcription.lesson_speakers import delete_speaker_links
from app.services.transcription.multimodal_transcribe import (
    CHUNK_AUDIO_ARGS,
    CHUNK_AUDIO_FORMAT,
    MultimodalTranscriptionError,
    ffmpeg_executable,
)

logger = logging.getLogger(__name__)

# Upload limits: raw file size, and duration once encoded.
MAX_VOICE_SAMPLE_UPLOAD_BYTES = 10 * 1024 * 1024
MIN_VOICE_SAMPLE_SECONDS = 1.0
MAX_VOICE_SAMPLE_SECONDS = 30.0

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")


class SpeakerNotFoundError(Exception):
    """No speaker with this id."""


class VoiceSampleError(Exception):
    """The uploaded voice sample is invalid (unreadable, too long, too short...)."""


@dataclass(frozen=True)
class EncodedVoiceSample:
    data: bytes
    format: str
    duration: float


# ── Voice sample encoding ─────────────────────────────────────────────────────


def _run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    try:
        executable = ffmpeg_executable()
    except MultimodalTranscriptionError as exc:
        raise VoiceSampleError(str(exc)) from exc
    command = [executable, "-hide_banner", "-nostdin", *args]
    return subprocess.run(command, capture_output=True, text=True, errors="replace")


def _read_duration(path: Path) -> float:
    result = _run_ffmpeg(["-i", str(path), "-f", "null", "-"])
    match = _DURATION_RE.search(result.stderr)
    if result.returncode != 0 or not match:
        raise VoiceSampleError("Could not read the duration of the voice sample")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def encode_voice_sample(raw: bytes) -> EncodedVoiceSample:
    """Re-encode any audio file ffmpeg can read into the multimodal chunk format."""
    if not raw:
        raise VoiceSampleError("The voice sample file is empty")
    if len(raw) > MAX_VOICE_SAMPLE_UPLOAD_BYTES:
        raise VoiceSampleError(
            f"The voice sample file exceeds {MAX_VOICE_SAMPLE_UPLOAD_BYTES // (1024 * 1024)} MB"
        )
    with tempfile.TemporaryDirectory(prefix="voice_sample_") as tmp:
        source = Path(tmp) / "source"
        target = Path(tmp) / f"sample.{CHUNK_AUDIO_FORMAT}"
        source.write_bytes(raw)
        result = _run_ffmpeg(["-loglevel", "error", "-i", str(source), *CHUNK_AUDIO_ARGS, str(target)])
        if result.returncode != 0 or not target.exists():
            tail = "\n".join(result.stderr.strip().splitlines()[-3:])
            logger.warning("Voice sample encoding failed: %s", tail)
            raise VoiceSampleError("The file could not be read as audio")
        duration = _read_duration(target)
        if duration < MIN_VOICE_SAMPLE_SECONDS:
            raise VoiceSampleError(
                f"The voice sample is too short (minimum {MIN_VOICE_SAMPLE_SECONDS:g} s)"
            )
        if duration > MAX_VOICE_SAMPLE_SECONDS:
            raise VoiceSampleError(
                f"The voice sample is too long ({duration:.0f} s, maximum {MAX_VOICE_SAMPLE_SECONDS:g} s)"
            )
        return EncodedVoiceSample(data=target.read_bytes(), format=CHUNK_AUDIO_FORMAT, duration=duration)


# ── CRUD ──────────────────────────────────────────────────────────────────────


def to_response(speaker: Speaker) -> SpeakerResponse:
    return SpeakerResponse(
        id=speaker.id,
        name=speaker.name,
        sort_order=speaker.sort_order,
        has_voice_sample=speaker.voice_sample_size is not None,
        voice_sample_format=speaker.voice_sample_format,
        voice_sample_duration=speaker.voice_sample_duration,
        voice_sample_size=speaker.voice_sample_size,
        created_at=speaker.created_at,
        updated_at=speaker.updated_at,
    )


def list_speakers(session: Session) -> list[Speaker]:
    """All speakers in display order (the first one is the default speaker), without audio."""
    return list(
        session.exec(
            select(Speaker)
            .options(defer(Speaker.voice_sample))
            .order_by(Speaker.sort_order, Speaker.id)
        ).all()
    )


def get_speaker(session: Session, speaker_id: int) -> Speaker:
    speaker = session.get(Speaker, speaker_id)
    if speaker is None:
        raise SpeakerNotFoundError(speaker_id)
    return speaker


def create_speaker(session: Session, name: str) -> Speaker:
    """Create a speaker at the end of the display order."""
    max_order = session.exec(select(func.max(Speaker.sort_order))).one()
    speaker = Speaker(name=name, sort_order=(max_order + 1) if max_order is not None else 0)
    session.add(speaker)
    session.commit()
    session.refresh(speaker)
    return speaker


def update_speaker(session: Session, speaker_id: int, name: str | None) -> Speaker:
    speaker = get_speaker(session, speaker_id)
    if name is not None:
        speaker.name = name
    speaker.updated_at = datetime.utcnow()
    session.add(speaker)
    session.commit()
    session.refresh(speaker)
    return speaker


def delete_speaker(session: Session, speaker_id: int) -> None:
    speaker = get_speaker(session, speaker_id)
    # Lessons that only had this speaker go back to the default speaker.
    delete_speaker_links(session, speaker_id)
    session.delete(speaker)
    session.commit()


def move_speaker(session: Session, speaker_id: int, direction: str) -> list[Speaker]:
    """Swap a speaker with its neighbour in the display order; returns the new order.

    Orders are renumbered 0..n-1 so duplicates (e.g. from older data) cannot
    make a swap a no-op.
    """
    speakers = list_speakers(session)
    index = next((i for i, s in enumerate(speakers) if s.id == speaker_id), None)
    if index is None:
        raise SpeakerNotFoundError(speaker_id)
    other = index - 1 if direction == "up" else index + 1
    if 0 <= other < len(speakers):
        speakers[index], speakers[other] = speakers[other], speakers[index]
    for position, speaker in enumerate(speakers):
        if speaker.sort_order != position:
            speaker.sort_order = position
            session.add(speaker)
    session.commit()
    return list_speakers(session)


def set_voice_sample(session: Session, speaker_id: int, raw: bytes) -> Speaker:
    """Encode and store a voice sample, replacing the previous one."""
    speaker = get_speaker(session, speaker_id)
    sample = encode_voice_sample(raw)
    speaker.voice_sample = sample.data
    speaker.voice_sample_format = sample.format
    speaker.voice_sample_duration = round(sample.duration, 2)
    speaker.voice_sample_size = len(sample.data)
    speaker.updated_at = datetime.utcnow()
    session.add(speaker)
    session.commit()
    session.refresh(speaker)
    logger.info(
        "Speaker %s: voice sample stored (%.1f s, %s bytes)",
        speaker.id,
        sample.duration,
        len(sample.data),
    )
    return speaker


def clear_voice_sample(session: Session, speaker_id: int) -> Speaker:
    speaker = get_speaker(session, speaker_id)
    speaker.voice_sample = None
    speaker.voice_sample_format = None
    speaker.voice_sample_duration = None
    speaker.voice_sample_size = None
    speaker.updated_at = datetime.utcnow()
    session.add(speaker)
    session.commit()
    session.refresh(speaker)
    return speaker


def get_voice_sample(session: Session, speaker_id: int) -> tuple[bytes, str] | None:
    """The stored sample bytes and their format, or None if the speaker has none."""
    speaker = get_speaker(session, speaker_id)
    if speaker.voice_sample is None or speaker.voice_sample_format is None:
        return None
    return speaker.voice_sample, speaker.voice_sample_format

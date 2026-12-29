"""Speakers of a lesson.

A lesson either has an explicit list of speakers (lesson_speaker rows) or
none, in which case it uses the default speaker: the first speaker in the
display order. Lessons created before speakers existed therefore use the
default speaker without any backfill, and follow it if the order changes.
"""

from sqlalchemy import delete
from sqlalchemy.orm import defer
from sqlmodel import Session, select

from app.models import LessonSpeaker, Speaker


class UnknownSpeakerError(Exception):
    """A speaker id given for a lesson does not exist."""

    def __init__(self, speaker_ids: list[int]) -> None:
        super().__init__(f"Unknown speaker id(s): {', '.join(map(str, speaker_ids))}")
        self.speaker_ids = speaker_ids


def get_default_speaker(session: Session) -> Speaker | None:
    return session.exec(
        select(Speaker).options(defer(Speaker.voice_sample)).order_by(Speaker.sort_order, Speaker.id).limit(1)
    ).first()


def get_lesson_speakers(
    session: Session, lesson_id: int, with_voice_samples: bool = False
) -> tuple[list[Speaker], bool]:
    """The speakers of a lesson in display order, and whether it is the default.

    Returns ``([default speaker], True)`` when the lesson has no explicit
    speakers (``([], True)`` if no speaker exists at all). Voice sample bytes
    are only loaded when ``with_voice_samples`` is set (transcription).
    """
    query = (
        select(Speaker)
        .join(LessonSpeaker, LessonSpeaker.speaker_id == Speaker.id)
        .where(LessonSpeaker.lesson_id == lesson_id)
        .order_by(Speaker.sort_order, Speaker.id)
    )
    if not with_voice_samples:
        query = query.options(defer(Speaker.voice_sample))
    speakers = list(session.exec(query).all())
    if speakers:
        return speakers, False
    default = get_default_speaker(session)
    if default is not None and with_voice_samples:
        session.refresh(default)  # load the deferred voice sample
    return ([default] if default else []), True


def validate_speaker_ids(session: Session, speaker_ids: list[int]) -> list[int]:
    """Deduplicate the ids (order kept) and check they all exist."""
    unique_ids = list(dict.fromkeys(speaker_ids))
    if not unique_ids:
        return []
    found = set(session.exec(select(Speaker.id).where(Speaker.id.in_(unique_ids))).all())
    missing = [speaker_id for speaker_id in unique_ids if speaker_id not in found]
    if missing:
        raise UnknownSpeakerError(missing)
    return unique_ids


def set_lesson_speakers(session: Session, lesson_id: int, speaker_ids: list[int]) -> None:
    """Replace the speakers of a lesson; an empty list goes back to the default speaker.

    Does not commit: the caller commits with the rest of the lesson update.
    """
    unique_ids = validate_speaker_ids(session, speaker_ids)
    session.exec(delete(LessonSpeaker).where(LessonSpeaker.lesson_id == lesson_id))
    for speaker_id in unique_ids:
        session.add(LessonSpeaker(lesson_id=lesson_id, speaker_id=speaker_id))
    session.flush()


def delete_speaker_links(session: Session, speaker_id: int) -> None:
    """Remove a speaker from every lesson (the FK cascades too; SQLite tests do not enforce it)."""
    session.exec(delete(LessonSpeaker).where(LessonSpeaker.speaker_id == speaker_id))

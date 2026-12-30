"""SQLModel table model for lesson speakers."""

from datetime import datetime
from typing import Optional

from pydantic import NaiveDatetime
from sqlalchemy import Column, DateTime, LargeBinary, String
from sqlmodel import Field, SQLModel


class Speaker(SQLModel, table=True):
    """A person who may speak in lessons (rav, guest, ...).

    The voice sample is stored in the database, already encoded in the format
    sent to multimodal models (``voice_sample_format``, e.g. mono 64 kbit/s
    MP3), so it can be attached to a transcription call as is. Listing queries defer
    that column so they do not load the audio bytes.
    """

    __tablename__ = "speaker"
    __table_args__ = {"extend_existing": True}

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(sa_column=Column(String, nullable=False))
    # Display order; the first speaker is the default speaker of a lesson.
    sort_order: int = Field(default=0, index=True)
    voice_sample: Optional[bytes] = Field(
        default=None, sa_column=Column(LargeBinary, nullable=True)
    )
    voice_sample_format: Optional[str] = Field(default=None, sa_column=Column(String, nullable=True))
    voice_sample_duration: Optional[float] = Field(default=None)
    voice_sample_size: Optional[int] = Field(default=None)
    created_at: NaiveDatetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, nullable=False),
    )
    updated_at: NaiveDatetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, nullable=False, onupdate=datetime.utcnow),
    )

"""Pydantic schemas for speaker API requests and responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator


def _clean_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Speaker name must not be empty")
    return value


class SpeakerCreate(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        return _clean_name(value)


class SpeakerUpdate(BaseModel):
    name: str | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)


class SpeakerReorderRequest(BaseModel):
    direction: Literal["up", "down"]


class SpeakerSummary(BaseModel):
    """A speaker as listed on a lesson."""

    id: int
    name: str
    has_voice_sample: bool


class SpeakerResponse(BaseModel):
    """A speaker without its audio bytes (fetched from /speakers/{id}/voice-sample)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    sort_order: int
    has_voice_sample: bool
    voice_sample_format: str | None = None
    voice_sample_duration: float | None = None
    voice_sample_size: int | None = None
    created_at: datetime
    updated_at: datetime

"""Hashid encoding / decoding utilities for entity IDs (lessons, courses, themes)."""

import os
from hashids import Hashids
from fastapi import HTTPException

from app.core.settings import load_env_files

# Lazy singleton
_hashids: Hashids | None = None


def _get_hashids() -> Hashids:
    global _hashids
    if _hashids is None:
        load_env_files()  # HASHIDS_SALT
        salt = os.getenv("HASHIDS_SALT", "lessons-default-salt")
        _hashids = Hashids(salt=salt, min_length=8)
    return _hashids


def encode_id(int_id: int) -> str:
    """Encode a numeric ID into a hashid string."""
    return _get_hashids().encode(int_id)


def decode_id(hashid: str) -> int:
    """Decode a hashid string back to a numeric ID.

    Raises HTTPException(404) if the hashid is invalid.
    """
    result = _get_hashids().decode(hashid)
    if not result:
        raise HTTPException(status_code=404, detail="Invalid identifier")
    return result[0]

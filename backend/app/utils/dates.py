"""Dates as they are stored in the database."""

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Current UTC time, without a timezone like the columns: a timezone-aware date cannot be compared with them."""
    return datetime.now(UTC).replace(tzinfo=None)

"""Tests of the dates stored in the database."""

from datetime import UTC, datetime, timedelta

from app.utils.dates import utc_now


def test_utc_now_is_utc_without_a_timezone() -> None:
    now = utc_now()
    assert now.tzinfo is None
    assert abs(datetime.now(UTC) - now.replace(tzinfo=UTC)) < timedelta(seconds=5)

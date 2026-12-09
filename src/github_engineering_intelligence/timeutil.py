"""UTC time helpers shared by ingestion, metadata and silver.

All timestamps exchanged with metadata are ISO-8601 UTC strings ``YYYY-MM-DDTHH:MM:SSZ``.
Datetimes inside the pipeline are naive and represent UTC.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

HOUR_FORMAT = "%Y-%m-%dT%H:00:00Z"
ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def to_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def iso_z(value: datetime) -> str:
    return to_naive_utc(value).strftime(ISO_FORMAT)


def parse_iso_z(value: str) -> datetime:
    return to_naive_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def floor_hour(value: datetime) -> datetime:
    return to_naive_utc(value).replace(minute=0, second=0, microsecond=0)


def require_full_hour(value: datetime) -> datetime:
    value = to_naive_utc(value)
    if value.minute or value.second or value.microsecond:
        raise ValueError("Timestamps must align to full hours")
    return value


def hour_str(hour: datetime) -> str:
    """Canonical archive hour key, e.g. ``2026-11-01T00:00:00Z``."""
    return require_full_hour(hour).strftime(HOUR_FORMAT)


def parse_hour(value: str) -> datetime:
    return require_full_hour(parse_iso_z(value))


def hours_between(start: datetime, end: datetime) -> list[datetime]:
    current = start
    hours = []
    while current < end:
        hours.append(current)
        current += timedelta(hours=1)
    return hours

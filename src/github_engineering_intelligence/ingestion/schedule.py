"""Which archive hours a scheduled run should ingest."""

from __future__ import annotations

from datetime import datetime, timedelta

from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.timeutil import (
    floor_hour,
    hour_str,
    hours_between,
    parse_hour,
    require_full_hour,
    to_naive_utc,
)


def select_scheduled_hours(
    meta: MetadataStore,
    now: datetime,
    *,
    lag: timedelta = timedelta(hours=2),
    initial_start: datetime | None,
    max_archives: int,
    missing_retry_window: timedelta = timedelta(hours=24),
    max_attempts: int = 6,
) -> list[datetime]:
    """Hours in ``[start, floor(now - lag))`` that still need ingestion, oldest first.

    Selected: never attempted; ``failed`` with fewer than ``max_attempts`` attempts;
    ``missing`` while the hour is younger than ``missing_retry_window`` (GH Archive can
    publish late). ``start`` is ``initial_start`` or the earliest recorded hour.
    """
    if max_archives < 1:
        return []
    now = to_naive_utc(now)
    records = {record.archive_hour: record for record in meta.list_archives()}
    if initial_start is not None:
        start = require_full_hour(initial_start)
    elif records:
        start = parse_hour(min(records))
    else:
        return []
    end = floor_hour(now - lag)
    selected = []
    for hour in hours_between(start, end):
        record = records.get(hour_str(hour))
        if record is None:
            eligible = True
        elif record.status == "failed":
            eligible = record.attempt_count < max_attempts
        elif record.status == "missing":
            eligible = hour > now - missing_retry_window
        else:
            eligible = False
        if eligible:
            selected.append(hour)
            if len(selected) >= max_archives:
                break
    return selected

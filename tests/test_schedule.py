from datetime import datetime, timedelta

from github_engineering_intelligence.ingestion.schedule import select_scheduled_hours
from github_engineering_intelligence.timeutil import hour_str

NOW = datetime(2026, 11, 3, 12, 30)
START = datetime(2026, 11, 3, 0)


def record(meta, hour, status, attempts=1):
    key = hour_str(hour)
    for _ in range(attempts):
        attempt = meta.begin_archive(key, "u", "w")
        if status == "success":
            meta.complete_archive_success(key, attempt, "bronze/k", "a" * 64, 1, 1)
        else:
            meta.complete_archive_failure(key, attempt, status, "x")


def select(meta, **kwargs):
    options = {"initial_start": START, "max_archives": 100}
    options.update(kwargs)
    return select_scheduled_hours(meta, NOW, **options)


def test_lag_respected(meta):
    hours = select(meta)
    # now 12:30 - 2h = 10:30 -> hours before 10:00
    assert hours[-1] == datetime(2026, 11, 3, 9)
    assert len(hours) == 10
    assert select(meta, lag=timedelta(hours=5))[-1] == datetime(2026, 11, 3, 6)


def test_retries_failed_under_max(meta):
    record(meta, START, "success")
    record(meta, datetime(2026, 11, 3, 1), "failed", attempts=2)
    record(meta, datetime(2026, 11, 3, 2), "failed", attempts=6)
    hours = select(meta)
    assert START not in hours
    assert datetime(2026, 11, 3, 1) in hours
    assert datetime(2026, 11, 3, 2) not in hours


def test_missing_retry_window(meta):
    old = datetime(2026, 11, 2, 6)
    recent = datetime(2026, 11, 3, 3)
    record(meta, old, "missing")
    record(meta, recent, "missing")
    hours = select(meta, initial_start=datetime(2026, 11, 2, 6))
    assert old not in hours
    assert recent in hours


def test_max_archives_cap(meta):
    assert select(meta, max_archives=3) == [START + timedelta(hours=h) for h in range(3)]
    assert select(meta, max_archives=0) == []


def test_oldest_first(meta):
    record(meta, datetime(2026, 11, 3, 0), "success")
    record(meta, datetime(2026, 11, 3, 1), "success")
    hours = select(meta, initial_start=None)  # earliest recorded hour is the start
    assert hours == sorted(hours)
    assert hours[0] == datetime(2026, 11, 3, 2)


def test_no_records_and_no_start(meta):
    assert select(meta, initial_start=None) == []

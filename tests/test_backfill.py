from datetime import datetime

import pytest

from github_engineering_intelligence.ingestion import backfill
from github_engineering_intelligence.ingestion.bronze import IngestOutcome
from github_engineering_intelligence.timeutil import hour_str


def recorder(statuses=None):
    calls = []
    statuses = list(statuses or [])

    def ingest(hour):
        calls.append(hour)
        status = statuses.pop(0) if statuses else "success"
        return IngestOutcome(hour_str(hour), status)

    return ingest, calls


def run(start, end, ingest, max_archives=168):
    return backfill.backfill_archives(
        start, end, max_archives=max_archives, ingest=ingest, log=lambda s: None
    )


def test_successful_backfill():
    ingest, calls = recorder()
    summary = run(datetime(2026, 11, 1, 0), datetime(2026, 11, 1, 3), ingest)
    assert summary.ok is True
    assert calls == [datetime(2026, 11, 1, h) for h in range(3)]
    assert (summary.total, summary.successful) == (3, 3)


def test_backfill_with_missing_archive():
    ingest, calls = recorder(["success", "missing", "unchanged"])
    summary = run(datetime(2026, 11, 1, 0), datetime(2026, 11, 1, 3), ingest)
    assert summary.ok is False and len(calls) == 3
    assert (summary.successful, summary.missing, summary.failed) == (2, 1, 0)


def test_backfill_with_failed_and_skipped():
    ingest, _ = recorder(["failed", "skipped"])
    summary = run(datetime(2026, 11, 1, 0), datetime(2026, 11, 1, 2), ingest)
    assert summary.ok is False and summary.failed == 1 and summary.skipped == 1


def test_backfill_busy_archive_is_skipped_not_failed():
    ingest, calls = recorder(["success", "busy", "success"])
    summary = run(datetime(2026, 11, 1, 0), datetime(2026, 11, 1, 3), ingest)
    assert len(calls) == 3
    assert (summary.successful, summary.skipped, summary.failed) == (2, 1, 0)


def test_invalid_backfill_range():
    ingest, calls = recorder()
    with pytest.raises(ValueError):
        run(datetime(2026, 11, 2), datetime(2026, 11, 1), ingest)
    with pytest.raises(ValueError):
        run(datetime(2026, 11, 1), datetime(2026, 11, 1), ingest)
    assert calls == []


def test_unaligned_backfill_range():
    ingest, _ = recorder()
    with pytest.raises(ValueError):
        run(datetime(2026, 11, 1, 0, 30), datetime(2026, 11, 1, 3), ingest)


def test_max_archives_bound():
    ingest, calls = recorder()
    with pytest.raises(ValueError, match="max_archives"):
        run(datetime(2026, 11, 1, 0), datetime(2026, 11, 1, 5), ingest, max_archives=4)
    assert calls == []
    summary = run(datetime(2026, 11, 1, 0), datetime(2026, 11, 1, 4), ingest, max_archives=4)
    assert summary.total == 4


def test_end_exclusive():
    assert backfill.hour_range(datetime(2026, 11, 1, 22), datetime(2026, 11, 2, 1)) == [
        datetime(2026, 11, 1, 22),
        datetime(2026, 11, 1, 23),
        datetime(2026, 11, 2, 0),
    ]

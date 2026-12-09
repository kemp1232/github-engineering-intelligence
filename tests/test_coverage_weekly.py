"""Weekly coverage over metadata records (port of tests/test_weekly_coverage.py at 70c251c)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from github_engineering_intelligence.coverage.verified import (
    candidate_hours,
    coverage_fingerprint,
    verified_hours,
)
from github_engineering_intelligence.coverage.weekly import (
    calculate_weekly_coverage,
    get_week_start,
    parse_archive_hour,
)
from github_engineering_intelligence.metadata.models import (
    ArchiveRecord,
    SilverPartitionRecord,
    TransformationRecord,
)
from github_engineering_intelligence.silver.schema import SILVER_SCHEMA_VERSION
from github_engineering_intelligence.timeutil import hour_str

START = datetime(2026, 11, 2)


class Records:
    def __init__(self) -> None:
        self.archives: list[ArchiveRecord] = []
        self.transformations: list[TransformationRecord] = []
        self.partitions: dict[str, SilverPartitionRecord] = {}

    def add(self, hour, status="success", transformed=True, loaded=True, version=1):
        key = hour_str(hour)
        day = hour.date().isoformat()
        self.archives.append(
            ArchiveRecord(archive_hour=key, source_url="u", status=status, content_hash="h")
        )
        if transformed:
            self.transformations.append(
                TransformationRecord(
                    archive_hour=key,
                    content_hash="h",
                    silver_version=SILVER_SCHEMA_VERSION,
                    event_dates=[day],
                    raw_count=1,
                    valid_count=1,
                    quarantined_count=0,
                    duplicate_count=0,
                )
            )
        if loaded:
            self.partitions[day] = SilverPartitionRecord(
                event_date=day,
                object_key=f"silver/{day}.parquet",
                row_count=1,
                content_hash="c",
                version=version,
                schema_version=SILVER_SCHEMA_VERSION,
            )

    def coverage(self, consumed=None):
        return calculate_weekly_coverage(
            self.archives, self.transformations, self.partitions, consumed
        )


def test_week_start():
    assert get_week_start(date(2026, 11, 1)) == date(2026, 10, 26)
    assert get_week_start(date(2026, 11, 2)) == date(2026, 11, 2)


def test_parse_archive_hour():
    assert parse_archive_hour("2026-11-02-9.json.gz") == datetime(2026, 11, 2, 9)
    assert parse_archive_hour("2026-11-02T09:00:00Z") == datetime(2026, 11, 2, 9)
    with pytest.raises(ValueError):
        parse_archive_hour("2026-11-02T09:30:00Z")


def test_empty_metadata():
    assert Records().coverage() == []


def test_partial_week():
    r = Records()
    for offset in range(12):
        r.add(START + timedelta(hours=offset))
    [result] = r.coverage()
    assert result["ingested_hours"] == 12
    assert result["transformed_hours"] == 12
    assert result["loaded_candidate_hours"] == 12
    assert result["coverage_pct"] == 7.14
    assert result["coverage_status"] == "partial"
    assert result["verified_loaded_hours"] == 0
    assert result["verified_coverage_status"] == "missing"


def test_complete_candidate_week():
    r = Records()
    for offset in range(168):
        r.add(START + timedelta(hours=offset))
    [result] = r.coverage()
    assert result["loaded_candidate_hours"] == 168
    assert result["coverage_pct"] == 100
    assert result["coverage_status"] == "complete"


def test_complete_verified_week_requires_consumed_versions():
    r = Records()
    for offset in range(168):
        r.add(START + timedelta(hours=offset))
    consumed = {d: p.version for d, p in r.partitions.items()}
    [result] = r.coverage(consumed)
    assert result["verified_loaded_hours"] == 168
    assert result["verified_coverage_status"] == "complete"
    # One partition rebuilt after the Gold build -> its 24 hours are no longer verified.
    consumed["2026-11-03"] = 0
    [stale] = r.coverage(consumed)
    assert stale["verified_loaded_hours"] == 144
    assert stale["verified_coverage_status"] == "partial"


def test_failed_ingestion_excluded():
    r = Records()
    r.add(START, status="failed")
    [result] = r.coverage()
    assert result["ingested_hours"] == 0
    assert result["transformed_hours"] == 1
    assert result["loaded_candidate_hours"] == 0


def test_untransformed_archive():
    r = Records()
    r.add(START, transformed=False, loaded=False)
    [result] = r.coverage()
    assert result["ingested_hours"] == 1
    assert result["transformed_hours"] == 0
    assert result["loaded_candidate_hours"] == 0


def test_unloaded_partition():
    r = Records()
    r.add(START, loaded=False)
    [result] = r.coverage()
    assert result["ingested_hours"] == 1
    assert result["transformed_hours"] == 1
    assert result["loaded_candidate_hours"] == 0


def test_stale_transformation_hash_not_transformed():
    r = Records()
    r.add(START)
    r.transformations[0] = TransformationRecord(
        **{**r.transformations[0].__dict__, "content_hash": "other"}
    )
    [result] = r.coverage()
    assert result["transformed_hours"] == 0
    assert result["loaded_candidate_hours"] == 0


def test_folded_deleted_partition_still_counts():
    r = Records()
    r.add(START)
    day = START.date().isoformat()
    p = r.partitions[day]
    r.partitions[day] = SilverPartitionRecord(
        **{**p.__dict__, "object_deleted_at": "2026-12-01T00:00:00Z", "folded_version": 1}
    )
    assert r.coverage()[0]["loaded_candidate_hours"] == 1
    r.partitions[day] = SilverPartitionRecord(
        **{**p.__dict__, "object_deleted_at": "2026-12-01T00:00:00Z", "folded_version": None}
    )
    assert r.coverage()[0]["loaded_candidate_hours"] == 0


def test_missing_week_between_observations():
    r = Records()
    r.add(START)
    r.add(START + timedelta(weeks=2))
    results = r.coverage()
    assert len(results) == 3
    missing_week = results[1]
    assert missing_week["week_start"] == "2026-11-09"
    assert missing_week["coverage_pct"] == 0
    assert missing_week["coverage_status"] == "missing"


def test_verified_and_candidate_hours_helpers():
    r = Records()
    r.add(START)
    r.add(START + timedelta(days=1))
    consumed = {START.date().isoformat(): 1}
    assert candidate_hours(r.archives, r.transformations, r.partitions) == {
        START,
        START + timedelta(days=1),
    }
    assert verified_hours(r.archives, r.transformations, r.partitions, consumed) == {START}


def test_coverage_fingerprint_ignores_built_at_and_order():
    rows = [
        {"week_start": "2026-11-09", "verified_loaded_hours": 1, "built_at": "a"},
        {"week_start": "2026-11-02", "verified_loaded_hours": 2, "built_at": "b"},
    ]
    other = [
        {"week_start": "2026-11-02", "verified_loaded_hours": 2, "built_at": "x"},
        {"week_start": "2026-11-09", "verified_loaded_hours": 1, "built_at": "y"},
    ]
    assert coverage_fingerprint(rows) == coverage_fingerprint(other)
    changed = [dict(other[0]), {**other[1], "verified_loaded_hours": 2}]
    assert coverage_fingerprint(changed) != coverage_fingerprint(rows)


def test_coverage_fingerprint_rejects_empty_and_duplicates():
    with pytest.raises(ValueError, match="empty"):
        coverage_fingerprint([])
    with pytest.raises(ValueError, match="duplicate"):
        coverage_fingerprint([{"week_start": "2026-11-02"}, {"week_start": "2026-11-02"}])

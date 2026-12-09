import sqlite3
from datetime import timedelta

import pytest

from github_engineering_intelligence.metadata.models import (
    CoverageWeekRow,
    PublicationRecord,
    QualityResult,
    SilverPartitionRecord,
    TransformationRecord,
)
from github_engineering_intelligence.metadata.store import (
    STALE_RECOVERED_MESSAGE,
    ArchiveBusyError,
    MetadataConflictError,
    StaleAttemptError,
)

HOUR = "2026-11-01T00:00:00Z"
SHA = "a" * 64


def test_archive_transitions_happy_path(meta, clock):
    attempt = meta.begin_archive(HOUR, "https://x/2026-11-01-0.json.gz", "w1")
    assert attempt == 1
    record = meta.get_archive(HOUR)
    assert record.status == "processing" and record.lease_owner == "w1"
    clock.advance(minutes=1)
    meta.complete_archive_success(HOUR, attempt, "bronze/k", SHA, 123, 10)
    record = meta.get_archive(HOUR)
    assert (record.status, record.content_hash, record.size_bytes) == ("success", SHA, 123)
    assert record.lease_owner is None and record.ingested_at == "2026-11-03T12:01:00Z"

    # Re-ingest: attempt increments, previous object fields are kept until completion.
    attempt = meta.begin_archive(HOUR, "https://x", "w2")
    assert attempt == 2
    assert meta.get_archive(HOUR).content_hash == SHA
    meta.complete_archive_failure(HOUR, attempt, "missing", "404")
    record = meta.get_archive(HOUR)
    assert record.status == "missing" and record.error_message == "404"


def test_attempt_guard_rejects_stale_completion(meta, clock):
    first = meta.begin_archive(HOUR, "u", "w1")
    with pytest.raises(ArchiveBusyError):
        meta.begin_archive(HOUR, "u", "w2")  # fresh processing lease
    clock.advance(hours=3)
    second = meta.begin_archive(HOUR, "u", "w2")  # stale lease taken over
    assert second == first + 1
    with pytest.raises(StaleAttemptError):
        meta.complete_archive_success(HOUR, first, "bronze/k", SHA, 1, 1)
    with pytest.raises(StaleAttemptError):
        meta.complete_archive_failure(HOUR, first, "failed", "late")
    meta.complete_archive_success(HOUR, second, "bronze/k", SHA, 1, 1)


def test_success_requires_fields(meta):
    attempt = meta.begin_archive(HOUR, "u", "w1")
    with pytest.raises(sqlite3.IntegrityError):
        meta.complete_archive_success(HOUR, attempt, None, None, None, 0)
    with pytest.raises(sqlite3.IntegrityError):
        meta.complete_archive_success(HOUR, attempt, "bronze/k", "short", 1, 1)
    assert meta.get_archive(HOUR).status == "processing"


def test_recover_stale_processing(meta, clock):
    meta.begin_archive(HOUR, "u", "w1")
    clock.advance(hours=3)
    assert meta.recover_stale_processing(timedelta(hours=2)) == [HOUR]
    record = meta.get_archive(HOUR)
    assert record.status == "failed" and record.error_message == STALE_RECOVERED_MESSAGE


def test_not_recover_fresh_processing(meta, clock):
    meta.begin_archive(HOUR, "u", "w1")
    clock.advance(minutes=30)
    assert meta.recover_stale_processing(timedelta(hours=2)) == []
    assert meta.get_archive(HOUR).status == "processing"


def _partition(event_date="2026-11-01", version=1):
    return SilverPartitionRecord(
        event_date=event_date,
        object_key=f"silver/events/event_date={event_date}/{SHA}.parquet",
        row_count=5,
        content_hash=SHA,
        version=version,
        schema_version=1,
        source_archives=[HOUR],
    )


def _transformation():
    return TransformationRecord(
        archive_hour=HOUR,
        content_hash=SHA,
        silver_version=1,
        event_dates=["2026-11-01"],
        raw_count=6,
        valid_count=5,
        quarantined_count=1,
        duplicate_count=0,
    )


def test_commit_silver_writes_all(meta):
    meta.commit_silver(
        [_partition()],
        [_transformation()],
        [],
        {HOUR: ["2026-11-01"]},
        [QualityResult("archive", HOUR, "silver_reconciliation", "pass", 6, 6)],
        "run-1",
    )
    assert meta.get_silver_partitions()["2026-11-01"].version == 1
    assert meta.get_transformations()[HOUR].run_id == "run-1"
    rows = meta.ex.query("SELECT * FROM data_quality_results")
    assert len(rows) == 1 and rows[0]["run_id"] == "run-1"


def test_commit_silver_atomic_rollback(meta):
    bad = QualityResult("archive", HOUR, "x", "bogus-status")  # violates CHECK
    with pytest.raises(sqlite3.IntegrityError):
        meta.commit_silver([_partition()], [_transformation()], [], {}, [bad], "run-1")
    assert meta.get_silver_partitions() == {}
    assert meta.get_transformations() == {}


def _publication(version_id):
    return PublicationRecord(
        version_id=version_id,
        manifest_key=f"gold/snapshots/{version_id}/manifest.json",
        manifest_sha256=SHA,
        status="staged",
        strategy="full_rebuild",
        created_at="2026-11-03T12:00:00Z",
        row_counts={"overview": 3},
        model_fingerprint="m",
        coverage_fingerprint="c",
    )


def test_publication_status_cas(meta):
    meta.record_publication(_publication("v1"))
    assert meta.set_publication_status("v1", "staged", "validated") is True
    assert meta.set_publication_status("v1", "staged", "validated") is False  # lost CAS
    assert meta.set_publication_status("v1", "validated", "failed", "cas_lost") is True
    record = meta.ex.query("SELECT * FROM gold_publications WHERE version_id = 'v1'")[0]
    assert record["status"] == "failed" and record["error_message"] == "cas_lost"
    assert record["validated_at"] is not None


def test_publish_supersedes_previous(meta):
    meta.commit_silver([_partition()], [], [], {}, [], "r")
    for version in ("v1", "v2"):
        meta.record_publication(_publication(version))
        meta.set_publication_status(version, "staged", "validated")
    meta.publish("v1", None, [], {"2026-11-01": 1})
    meta.publish(
        "v2",
        "v1",
        [CoverageWeekRow("2026-10-26", 10, 10, 10, 5.95, "partial")],
        {"2026-11-01": 1},
    )
    assert meta.get_published().version_id == "v2"
    statuses = {p.version_id: p.status for p in meta.list_publications()}
    assert statuses == {"v1": "superseded", "v2": "published"}
    partition = meta.get_silver_partitions()["2026-11-01"]
    assert partition.folded_gold_version == "v2" and partition.folded_version == 1
    week = meta.ex.query("SELECT * FROM coverage_weeks")[0]
    assert week["gold_version_id"] == "v2" and week["status"] == "partial"
    meta.record_publication(_publication("v3"))  # still staged, cannot be published
    with pytest.raises(MetadataConflictError):
        meta.publish("v3", "v2", [], {})
    assert meta.get_published().version_id == "v2"


def test_runs_start_finish_list(meta, clock):
    meta.start_run("r1", "schedule", "abc")
    clock.advance(minutes=5)
    meta.start_run("r2", "manual", None)
    meta.finish_run("r1", "succeeded", {"archives": 3})
    with pytest.raises(MetadataConflictError):
        meta.finish_run("r1", "failed", {})
    runs = meta.list_runs(10)
    assert [r.run_id for r in runs] == ["r2", "r1"]
    assert runs[1].stats == {"archives": 3} and runs[1].finished_at is not None
    assert runs[0].status == "running"
    assert len(meta.list_runs(1)) == 1


def test_mark_archive_removed(meta):
    attempt = meta.begin_archive(HOUR, "u", "w1")
    meta.complete_archive_success(HOUR, attempt, "bronze/k", SHA, 1, 1)
    assert meta.mark_archive_removed(HOUR, "removed by operator") is True
    assert meta.get_archive(HOUR).status == "missing"
    assert meta.mark_archive_removed("2026-11-01T05:00:00Z", "x") is False

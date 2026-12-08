import json
import sqlite3

import pytest

from github_engineering_intelligence.coverage.verified import (
    calculate_verified_coverage,
    get_verified_loaded_dates,
)


EVENT_DATE = "2026-11-02"

PARTITION_METADATA = {
    "content_hash": "current-hash",
    "file_count": 2,
    "file_size_bytes": 1024,
}


@pytest.fixture
def metadata(tmp_path):

    with sqlite3.connect(
        tmp_path / "ingestion.db"
    ) as conn:

        conn.execute("""
            CREATE TABLE ingestion_manifest (
                archive_hour TEXT PRIMARY KEY,
                status TEXT NOT NULL
            )
        """)

        conn.execute("""
            INSERT INTO ingestion_manifest
            VALUES (
                '2026-11-02T00:00:00Z',
                'success'
            )
        """)

    with sqlite3.connect(
        tmp_path / "transformation.db"
    ) as conn:

        conn.execute("""
            CREATE TABLE transformation_manifest (
                archive_name TEXT PRIMARY KEY,
                event_dates TEXT NOT NULL
            )
        """)

        conn.execute(
            """
            INSERT INTO transformation_manifest
            VALUES (?, ?)
            """,
            (
                "2026-11-02-0.json.gz",
                json.dumps([EVENT_DATE]),
            ),
        )

    with sqlite3.connect(
        tmp_path / "loading.db"
    ) as conn:

        conn.execute("""
            CREATE TABLE loading_manifest (
                event_date TEXT PRIMARY KEY,
                content_hash TEXT NOT NULL,
                file_count INTEGER NOT NULL,
                file_size_bytes INTEGER NOT NULL,
                row_count INTEGER NOT NULL,
                schema_version INTEGER NOT NULL
            )
        """)

        conn.execute(
            """
            INSERT INTO loading_manifest
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                EVENT_DATE,
                "current-hash",
                2,
                1024,
                100,
                1,
            ),
        )

    return tmp_path


def test_matching_partition(metadata):

    verified = get_verified_loaded_dates(
        metadata,
        {EVENT_DATE: PARTITION_METADATA},
    )

    assert verified == {EVENT_DATE}


def test_stale_partition_hash(metadata):

    stale_partition = {
        **PARTITION_METADATA,
        "content_hash": "different-hash",
    }

    verified = get_verified_loaded_dates(
        metadata,
        {EVENT_DATE: stale_partition},
    )

    assert verified == set()


def test_partition_file_count_mismatch(metadata):

    changed_partition = {
        **PARTITION_METADATA,
        "file_count": 3,
    }

    verified = get_verified_loaded_dates(
        metadata,
        {EVENT_DATE: changed_partition},
    )

    assert verified == set()


def test_partition_size_mismatch(metadata):

    changed_partition = {
        **PARTITION_METADATA,
        "file_size_bytes": 2048,
    }

    verified = get_verified_loaded_dates(
        metadata,
        {EVENT_DATE: changed_partition},
    )

    assert verified == set()


def test_missing_silver_partition(metadata):

    verified = get_verified_loaded_dates(
        metadata,
        {},
    )

    assert verified == set()


def test_current_gold_checkpoint(metadata):

    results = calculate_verified_coverage(
        metadata_path=metadata,
        silver_partitions={
            EVENT_DATE: PARTITION_METADATA
        },
        gold_checkpoint_current=True,
    )

    result = results[0]

    assert result["loaded_candidate_hours"] == 1
    assert result["verified_loaded_hours"] == 1
    assert result["verified_gold_hours"] == 1
    assert result["gold_checkpoint_current"] is True

    assert (
        result["has_complete_checkpoint_coverage"]
        is False
    )


def test_stale_gold_checkpoint(metadata):

    results = calculate_verified_coverage(
        metadata_path=metadata,
        silver_partitions={
            EVENT_DATE: PARTITION_METADATA
        },
        gold_checkpoint_current=False,
    )

    result = results[0]

    assert result["verified_loaded_hours"] == 1
    assert result["verified_gold_hours"] == 0
    assert result["gold_checkpoint_current"] is False


def test_candidate_is_not_verified(metadata):

    stale_partition = {
        **PARTITION_METADATA,
        "content_hash": "different-hash",
    }

    results = calculate_verified_coverage(
        metadata_path=metadata,
        silver_partitions={
            EVENT_DATE: stale_partition
        },
        gold_checkpoint_current=True,
    )

    result = results[0]

    assert result["loaded_candidate_hours"] == 1
    assert result["verified_loaded_hours"] == 0
    assert result["verified_gold_hours"] == 0

    assert (
        result["has_complete_checkpoint_coverage"]
        is False
    )
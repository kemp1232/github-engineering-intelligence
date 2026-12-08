import json
import sqlite3

from datetime import date, datetime, timedelta, timezone

from github_engineering_intelligence.coverage.weekly import (
    calculate_weekly_coverage,
    get_week_start,
    parse_archive_hour,
)


def initialize_metadata(path):
    with sqlite3.connect(path / "ingestion.db") as conn:
        conn.execute("""
            CREATE TABLE ingestion_manifest (
                archive_hour TEXT PRIMARY KEY,
                status TEXT NOT NULL
            )
        """)

    with sqlite3.connect(path / "transformation.db") as conn:
        conn.execute("""
            CREATE TABLE transformation_manifest (
                archive_name TEXT PRIMARY KEY,
                event_dates TEXT NOT NULL
            )
        """)

    with sqlite3.connect(path / "loading.db") as conn:
        conn.execute("""
            CREATE TABLE loading_manifest (
                event_date TEXT PRIMARY KEY,
                content_hash TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                schema_version INTEGER NOT NULL
            )
        """)


def add_archive(
    path,
    hour,
    status="success",
    transformed=True,
    loaded=True,
):
    event_date = hour.date().isoformat()

    archive_name = (
        f"{event_date}-{hour.hour}.json.gz"
    )

    with sqlite3.connect(path / "ingestion.db") as conn:
        conn.execute(
            """
            INSERT INTO ingestion_manifest
            VALUES (?, ?)
            """,
            (hour.isoformat(), status),
        )

    if transformed:
        with sqlite3.connect(
            path / "transformation.db"
        ) as conn:
            conn.execute(
                """
                INSERT INTO transformation_manifest
                VALUES (?, ?)
                """,
                (
                    archive_name,
                    json.dumps([event_date]),
                ),
            )

    if loaded:
        with sqlite3.connect(
            path / "loading.db"
        ) as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO loading_manifest
                VALUES (?, ?, ?, ?)
                """,
                (event_date, "test-hash", 100, 1),
            )


def test_week_start():
    assert get_week_start(
        date(2026, 11, 1)
    ) == date(2026, 10, 26)

    assert get_week_start(
        date(2026, 11, 2)
    ) == date(2026, 11, 2)


def test_parse_archive_hour():
    assert parse_archive_hour(
        "2026-11-02-9.json.gz"
    ) == datetime(
        2026, 11, 2, 9,
        tzinfo=timezone.utc,
    )


def test_empty_metadata(tmp_path):
    initialize_metadata(tmp_path)

    assert calculate_weekly_coverage(tmp_path) == []


def test_partial_week(tmp_path):
    initialize_metadata(tmp_path)

    start = datetime(
        2026, 11, 2,
        tzinfo=timezone.utc,
    )

    for offset in range(12):
        add_archive(
            tmp_path,
            start + timedelta(hours=offset),
        )

    results = calculate_weekly_coverage(tmp_path)

    assert len(results) == 1

    result = results[0]

    assert result["ingested_hours"] == 12
    assert result["transformed_hours"] == 12
    assert result["loaded_candidate_hours"] == 12
    assert result["coverage_pct"] == 7.14
    assert result["coverage_status"] == "partial"


def test_complete_candidate_week(tmp_path):
    initialize_metadata(tmp_path)

    start = datetime(
        2026, 11, 2,
        tzinfo=timezone.utc,
    )

    for offset in range(168):
        add_archive(
            tmp_path,
            start + timedelta(hours=offset),
        )

    result = calculate_weekly_coverage(tmp_path)[0]

    assert result["loaded_candidate_hours"] == 168
    assert result["coverage_pct"] == 100
    assert result["coverage_status"] == "complete"


def test_failed_ingestion_excluded(tmp_path):
    initialize_metadata(tmp_path)

    start = datetime(
        2026, 11, 2,
        tzinfo=timezone.utc,
    )

    add_archive(
        tmp_path,
        start,
        status="failed",
    )

    result = calculate_weekly_coverage(tmp_path)[0]

    assert result["ingested_hours"] == 0
    assert result["transformed_hours"] == 1
    assert result["loaded_candidate_hours"] == 0


def test_untransformed_archive(tmp_path):
    initialize_metadata(tmp_path)

    add_archive(
        tmp_path,
        datetime(
            2026, 11, 2,
            tzinfo=timezone.utc,
        ),
        transformed=False,
        loaded=False,
    )

    result = calculate_weekly_coverage(tmp_path)[0]

    assert result["ingested_hours"] == 1
    assert result["transformed_hours"] == 0
    assert result["loaded_candidate_hours"] == 0


def test_unloaded_partition(tmp_path):
    initialize_metadata(tmp_path)

    add_archive(
        tmp_path,
        datetime(
            2026, 11, 2,
            tzinfo=timezone.utc,
        ),
        loaded=False,
    )

    result = calculate_weekly_coverage(tmp_path)[0]

    assert result["ingested_hours"] == 1
    assert result["transformed_hours"] == 1
    assert result["loaded_candidate_hours"] == 0


def test_missing_week_between_observations(tmp_path):
    initialize_metadata(tmp_path)

    start = datetime(
        2026, 11, 2,
        tzinfo=timezone.utc,
    )

    add_archive(tmp_path, start)

    add_archive(
        tmp_path,
        start + timedelta(weeks=2),
    )

    results = calculate_weekly_coverage(tmp_path)

    assert len(results) == 3

    missing_week = results[1]

    assert missing_week["week_start"] == "2026-11-09"
    assert missing_week["coverage_pct"] == 0
    assert missing_week["coverage_status"] == "missing"
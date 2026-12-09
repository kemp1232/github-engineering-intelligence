import sqlite3

import pytest

from github_engineering_intelligence.metadata.executor import SqliteExecutor
from github_engineering_intelligence.metadata.migrations import (
    SchemaOutOfDateError,
    apply_migrations,
    assert_schema_current,
    list_migrations,
    pending_migrations,
)

EXPECTED_TABLES = {
    "schema_migrations",
    "archives",
    "archive_transformations",
    "silver_partitions",
    "gold_publications",
    "pipeline_runs",
    "pipeline_lock",
    "data_quality_results",
    "storage_usage",
    "coverage_weeks",
}


@pytest.fixture
def fresh(tmp_path):
    ex = SqliteExecutor(tmp_path / "m.db")
    yield ex
    ex.close()


def _write(directory, name, sql):
    (directory / name).write_text(sql, encoding="utf-8")


def test_applies_all_in_order(fresh, tmp_path):
    directory = tmp_path / "migrations"
    directory.mkdir()
    _write(directory, "0002_second.sql", "ALTER TABLE t ADD COLUMN b TEXT;")
    _write(directory, "0001_first.sql", "CREATE TABLE t (a TEXT);")
    assert apply_migrations(fresh, directory) == ["0001_first.sql", "0002_second.sql"]
    names = [r["name"] for r in fresh.query("SELECT name FROM schema_migrations ORDER BY id")]
    assert names == ["0001_first.sql", "0002_second.sql"]
    fresh.execute("INSERT INTO t (a, b) VALUES ('x', 'y')")


def test_idempotent_reapply(fresh):
    first = apply_migrations(fresh)
    assert first == list_migrations()
    assert apply_migrations(fresh) == []


def test_pending_detected(fresh, tmp_path):
    with pytest.raises(SchemaOutOfDateError):
        assert_schema_current(fresh)
    apply_migrations(fresh)
    assert_schema_current(fresh)
    directory = tmp_path / "migrations"
    directory.mkdir()
    for name in list_migrations():
        _write(directory, name, "")
    _write(directory, "0099_new.sql", "CREATE TABLE z (a INTEGER);")
    assert pending_migrations(fresh, directory) == ["0099_new.sql"]


def test_failed_migration_rolls_back(fresh, tmp_path):
    directory = tmp_path / "migrations"
    directory.mkdir()
    _write(directory, "0001_bad.sql", "CREATE TABLE ok (a TEXT);\nCREATE TABLE broken (;")
    with pytest.raises(sqlite3.OperationalError):
        apply_migrations(fresh, directory)
    tables = {r["name"] for r in fresh.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "ok" not in tables
    assert pending_migrations(fresh, directory) == ["0001_bad.sql"]


def test_schema_tables_exist(executor):
    rows = executor.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    assert EXPECTED_TABLES <= {row["name"] for row in rows}


def test_check_constraints_reject_bad_status_and_hour(executor):
    with pytest.raises(sqlite3.IntegrityError):
        executor.execute(
            "INSERT INTO archives (archive_hour, source_url, status, updated_at) "
            "VALUES ('2026-11-01T00:00:00Z', 'u', 'done', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        executor.execute(
            "INSERT INTO archives (archive_hour, source_url, status, updated_at) "
            "VALUES ('2026-11-01 00:30', 'u', 'processing', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):  # success requires object fields
        executor.execute(
            "INSERT INTO archives (archive_hour, source_url, status, updated_at) "
            "VALUES ('2026-11-01T00:00:00Z', 'u', 'success', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):  # raw = valid + quarantined
        executor.execute(
            "INSERT INTO archive_transformations (archive_hour, content_hash, silver_version, "
            "event_dates, raw_count, valid_count, quarantined_count, duplicate_count, "
            "transformed_at) VALUES ('h', 'x', 1, '[]', 5, 3, 1, 0, 'now')"
        )


def test_single_published_unique_index(executor):
    sql = (
        "INSERT INTO gold_publications (version_id, manifest_key, manifest_sha256, status, "
        "strategy, created_at, row_counts, model_fingerprint, coverage_fingerprint) "
        "VALUES (?, 'k', 's', ?, 'full_rebuild', 'now', '{}', 'm', 'c')"
    )
    executor.execute(sql, ["v1", "published"])
    executor.execute(sql, ["v2", "superseded"])
    executor.execute(sql, ["v3", "superseded"])
    with pytest.raises(sqlite3.IntegrityError):
        executor.execute(sql, ["v4", "published"])


import sqlite3

import pytest

from contextlib import closing

from github_engineering_intelligence.transformations import (
    transformation_manifest as manifest,
)


@pytest.fixture
def isolated_manifest(tmp_path, monkeypatch):
    bronze_dir = tmp_path / "bronze"
    bronze_dir.mkdir()

    monkeypatch.setattr(
        manifest,
        "BRONZE_DIR",
        bronze_dir,
    )

    monkeypatch.setattr(
        manifest,
        "MANIFEST_PATH",
        tmp_path / "metadata" / "transformation.db",
    )

    manifest.initialize_manifest()

    return bronze_dir


def create_archive(
    bronze_dir,
    name="archive.json.gz",
    content=b"sample event",
):
    path = bronze_dir / name
    path.write_bytes(content)

    return path


def checkpoint_current_archives():
    current = manifest.scan_archives()

    event_dates = {
        name: ["2026-11-01"]
        for name in current
    }

    manifest.save_checkpoint(
        current,
        event_dates,
    )

    return current


def test_detect_new_archive(isolated_manifest):
    create_archive(isolated_manifest)

    current = manifest.scan_archives()
    processed = manifest.get_processed_archives()

    changes = manifest.detect_changes(
        current,
        processed,
    )

    assert changes["new"] == ["archive.json.gz"]
    assert changes["modified"] == []
    assert changes["removed"] == []
    assert changes["unchanged"] == []


def test_detect_unchanged_archive(isolated_manifest):
    create_archive(isolated_manifest)

    checkpoint_current_archives()

    current = manifest.scan_archives()
    processed = manifest.get_processed_archives()

    changes = manifest.detect_changes(
        current,
        processed,
    )

    assert changes["unchanged"] == ["archive.json.gz"]
    assert changes["new"] == []
    assert changes["modified"] == []
    assert changes["removed"] == []

    assert processed["archive.json.gz"]["event_dates"] == [
        "2026-11-01"
    ]


def test_detect_modified_archive(isolated_manifest):
    path = create_archive(isolated_manifest)

    checkpoint_current_archives()

    # Change the contents without changing the filename.
    path.write_bytes(b"modified event")

    changes = manifest.detect_changes(
        manifest.scan_archives(),
        manifest.get_processed_archives(),
    )

    assert changes["modified"] == ["archive.json.gz"]
    assert changes["unchanged"] == []


def test_detect_removed_archive(isolated_manifest):
    path = create_archive(isolated_manifest)

    checkpoint_current_archives()

    path.unlink()

    changes = manifest.detect_changes(
        manifest.scan_archives(),
        manifest.get_processed_archives(),
    )

    assert changes["removed"] == ["archive.json.gz"]


def test_schema_version_change(
    isolated_manifest,
    monkeypatch,
):
    create_archive(isolated_manifest)

    checkpoint_current_archives()

    monkeypatch.setattr(
        manifest,
        "SCHEMA_VERSION",
        manifest.SCHEMA_VERSION + 1,
    )

    changes = manifest.detect_changes(
        manifest.scan_archives(),
        manifest.get_processed_archives(),
    )

    assert changes["modified"] == ["archive.json.gz"]


def test_checkpoint_replacement(isolated_manifest):
    original = create_archive(
        isolated_manifest,
        "original.json.gz",
    )

    checkpoint_current_archives()

    original.unlink()

    create_archive(
        isolated_manifest,
        "replacement.json.gz",
    )

    checkpoint_current_archives()

    processed = manifest.get_processed_archives()

    assert set(processed) == {
        "replacement.json.gz"
    }


def test_checkpoint_transaction_rollback(
    isolated_manifest,
):
    create_archive(isolated_manifest)

    checkpoint_current_archives()

    before = manifest.get_processed_archives()

    # Force SQLite to reject subsequent inserts.
    with closing(manifest.get_connection()) as conn:
        with conn:
            conn.execute("""
                CREATE TRIGGER reject_checkpoint_insert
                BEFORE INSERT ON transformation_manifest
                BEGIN
                    SELECT RAISE(
                        ABORT,
                        'Simulated checkpoint failure'
                    );
                END;
            """)

    create_archive(
        isolated_manifest,
        "new.json.gz",
    )

    with pytest.raises(
        sqlite3.IntegrityError,
        match="Simulated checkpoint failure",
    ):
        checkpoint_current_archives()

    after = manifest.get_processed_archives()

    assert before == after

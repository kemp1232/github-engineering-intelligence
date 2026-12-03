
import sqlite3

import pytest

from github_engineering_intelligence.loading import (
    loading_manifest as manifest,
)


EVENT_DATE = "2026-11-01"


@pytest.fixture
def loading_db(tmp_path, monkeypatch):
    path = tmp_path / "metadata" / "loading.db"

    monkeypatch.setattr(
        manifest,
        "MANIFEST_PATH",
        path,
    )

    manifest.initialize_manifest()

    return path


@pytest.fixture
def metadata():
    return {
        "content_hash": "original-hash",
        "file_count": 4,
        "file_size_bytes": 1000,
    }


def test_manifest_initialization(loading_db):
    assert loading_db.is_file()

    assert manifest.get_loaded_partitions() == {}


def test_manifest_initialization_is_idempotent(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    before = manifest.get_loaded_partitions()

    manifest.initialize_manifest()

    assert manifest.get_loaded_partitions() == before


def test_new_partition_detection(
    loading_db,
    metadata,
):
    changes = manifest.detect_changes(
        {EVENT_DATE: metadata},
        manifest.get_loaded_partitions(),
    )

    assert changes == {
        "new": [EVENT_DATE],
        "modified": [],
        "removed": [],
        "unchanged": [],
    }


def test_checkpoint_persistence(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    loaded = manifest.get_loaded_partitions()

    checkpoint = loaded[EVENT_DATE]

    assert checkpoint["content_hash"] == "original-hash"
    assert checkpoint["file_count"] == 4
    assert checkpoint["file_size_bytes"] == 1000
    assert checkpoint["row_count"] == 100
    assert checkpoint["schema_version"] == manifest.SCHEMA_VERSION
    assert checkpoint["loaded_at"]


def test_unchanged_partition_detection(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    changes = manifest.detect_changes(
        {EVENT_DATE: metadata},
        manifest.get_loaded_partitions(),
    )

    assert changes == {
        "new": [],
        "modified": [],
        "removed": [],
        "unchanged": [EVENT_DATE],
    }


def test_modified_partition_detection(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    modified = {
        **metadata,
        "content_hash": "modified-hash",
    }

    changes = manifest.detect_changes(
        {EVENT_DATE: modified},
        manifest.get_loaded_partitions(),
    )

    assert changes["modified"] == [EVENT_DATE]
    assert changes["unchanged"] == []


def test_schema_version_change(
    loading_db,
    metadata,
    monkeypatch,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    monkeypatch.setattr(
        manifest,
        "SCHEMA_VERSION",
        manifest.SCHEMA_VERSION + 1,
    )

    changes = manifest.detect_changes(
        {EVENT_DATE: metadata},
        manifest.get_loaded_partitions(),
    )

    assert changes["modified"] == [EVENT_DATE]


def test_removed_partition_detection(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    changes = manifest.detect_changes(
        {},
        manifest.get_loaded_partitions(),
    )

    assert changes["removed"] == [EVENT_DATE]


def test_checkpoint_update(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    modified = {
        "content_hash": "modified-hash",
        "file_count": 5,
        "file_size_bytes": 2000,
    }

    manifest.save_checkpoint(
        EVENT_DATE, modified, 150
    )

    loaded = manifest.get_loaded_partitions()

    assert len(loaded) == 1

    checkpoint = loaded[EVENT_DATE]

    assert checkpoint["content_hash"] == "modified-hash"
    assert checkpoint["file_count"] == 5
    assert checkpoint["file_size_bytes"] == 2000
    assert checkpoint["row_count"] == 150


def test_checkpoint_removal(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    manifest.remove_checkpoint(EVENT_DATE)

    assert manifest.get_loaded_partitions() == {}


def test_removing_nonexistent_checkpoint(
    loading_db,
):
    manifest.remove_checkpoint(EVENT_DATE)

    assert manifest.get_loaded_partitions() == {}


def test_selective_checkpoint_update(
    loading_db,
    metadata,
):
    second_date = "2026-11-02"

    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    manifest.save_checkpoint(
        second_date, metadata, 200
    )

    before = manifest.get_loaded_partitions()

    modified = {
        **metadata,
        "content_hash": "modified-hash",
    }

    manifest.save_checkpoint(
        second_date, modified, 250
    )

    after = manifest.get_loaded_partitions()

    assert after[EVENT_DATE] == before[EVENT_DATE]

    assert after[second_date]["row_count"] == 250


@pytest.mark.parametrize(
    "field,value",
    [
        ("file_count", 0),
        ("file_count", -1),
        ("file_size_bytes", -1),
        ("row_count", -1),
    ],
)
def test_invalid_checkpoint_preserves_previous_state(
    loading_db,
    metadata,
    field,
    value,
):
    manifest.save_checkpoint(
        EVENT_DATE, metadata, 100
    )

    before = manifest.get_loaded_partitions()

    invalid_metadata = {
        **metadata,
        "content_hash": "invalid-hash",
    }

    row_count = 100

    if field == "row_count":
        row_count = value
    else:
        invalid_metadata[field] = value

    with pytest.raises(sqlite3.IntegrityError):
        manifest.save_checkpoint(
            EVENT_DATE,
            invalid_metadata,
            row_count,
        )

    after = manifest.get_loaded_partitions()

    assert after == before


def test_mixed_partition_changes(
    loading_db,
    metadata,
):
    manifest.save_checkpoint(
        "2026-11-01", metadata, 100
    )

    manifest.save_checkpoint(
        "2026-11-02", metadata, 200
    )

    manifest.save_checkpoint(
        "2026-11-03", metadata, 300
    )

    current = {
        "2026-11-01": metadata,
        "2026-11-02": {
            **metadata,
            "content_hash": "modified-hash",
        },
        "2026-11-04": metadata,
    }

    changes = manifest.detect_changes(
        current,
        manifest.get_loaded_partitions(),
    )

    assert changes == {
        "new": ["2026-11-04"],
        "modified": ["2026-11-02"],
        "removed": ["2026-11-03"],
        "unchanged": ["2026-11-01"],
    }

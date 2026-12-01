
import json
import shutil

import pytest

from github_engineering_intelligence.transformations import (
    transformation_manifest as manifest,
    publication,
)


PARTITION = "event_date=2026-11-02"


@pytest.fixture
def isolated_publication(tmp_path, monkeypatch):
    silver = tmp_path / "silver" / "events"
    quarantine = tmp_path / "quarantine" / "events"
    backup = tmp_path / "recovery" / "publication"

    silver.mkdir(parents=True)
    quarantine.mkdir(parents=True)

    monkeypatch.setattr(
        publication,
        "SILVER_PATH",
        silver,
    )

    monkeypatch.setattr(
        publication,
        "QUARANTINE_PATH",
        quarantine,
    )

    monkeypatch.setattr(
        publication,
        "BACKUP_PATH",
        backup,
    )

    monkeypatch.setattr(
        publication,
        "JOURNAL_PATH",
        backup / "journal.json",
    )

    monkeypatch.setattr(
        manifest,
        "MANIFEST_PATH",
        tmp_path / "metadata" / "transformation.db",
    )

    manifest.initialize_manifest()

    return {
        "silver": silver,
        "quarantine": quarantine,
        "backup": backup,
    }


def write_file(path, content):
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_bytes(content)


def create_archive_metadata():
    return {
        "archive.json.gz": {
            "content_hash": "test-content-hash",
            "file_size_bytes": 100,
        }
    }


def create_recovery_journal(
    paths,
    partition_existed=True,
):
    backup = paths["backup"]

    backup.mkdir(
        parents=True,
        exist_ok=True,
    )

    journal = {
        "partitions": [
            {
                "name": PARTITION,
                "existed": partition_existed,
            }
        ],
        "archives": create_archive_metadata(),
        "schema_version": manifest.SCHEMA_VERSION,
    }

    (backup / "journal.json").write_text(
        json.dumps(journal)
    )


def create_interrupted_publication(paths):
    partition = paths["silver"] / PARTITION

    write_file(
        partition / "original.parquet",
        b"original silver",
    )

    write_file(
        paths["quarantine"] / "original.parquet",
        b"original quarantine",
    )

    # Prepare backup.
    shutil.copytree(
        partition,
        paths["backup"] / "silver" / PARTITION,
    )

    shutil.copytree(
        paths["quarantine"],
        paths["backup"] / "quarantine",
    )

    create_recovery_journal(paths)

    # Simulate partially published data.
    shutil.rmtree(partition)

    write_file(
        partition / "replacement.parquet",
        b"replacement silver",
    )

    shutil.rmtree(paths["quarantine"])

    write_file(
        paths["quarantine"] / "replacement.parquet",
        b"replacement quarantine",
    )


def test_no_pending_publication(
    isolated_publication,
):
    paths = isolated_publication

    original = (
        paths["silver"]
        / PARTITION
        / "original.parquet"
    )

    write_file(original, b"original silver")

    publication.recover_pending_publication()

    assert original.read_bytes() == b"original silver"
    assert not paths["backup"].exists()


def test_rollback_uncommitted_publication(
    isolated_publication,
):
    paths = isolated_publication

    create_interrupted_publication(paths)

    publication.recover_pending_publication()

    partition = paths["silver"] / PARTITION

    assert (
        partition / "original.parquet"
    ).read_bytes() == b"original silver"

    assert not (
        partition / "replacement.parquet"
    ).exists()

    assert (
        paths["quarantine"] / "original.parquet"
    ).read_bytes() == b"original quarantine"

    assert not (
        paths["quarantine"] / "replacement.parquet"
    ).exists()

    assert manifest.get_processed_archives() == {}

    assert not paths["backup"].exists()


def test_recover_committed_publication(
    isolated_publication,
):
    paths = isolated_publication

    create_interrupted_publication(paths)

    # Simulate successful checkpoint commit before crash.
    manifest.save_checkpoint(
        create_archive_metadata(),
        {
            "archive.json.gz": ["2026-11-02"],
        },
    )

    publication.recover_pending_publication()

    partition = paths["silver"] / PARTITION

    assert (
        partition / "replacement.parquet"
    ).read_bytes() == b"replacement silver"

    assert not (
        partition / "original.parquet"
    ).exists()

    assert (
        paths["quarantine"] / "replacement.parquet"
    ).read_bytes() == b"replacement quarantine"

    assert len(
        manifest.get_processed_archives()
    ) == 1

    assert not paths["backup"].exists()


def test_rollback_new_partition(
    isolated_publication,
):
    paths = isolated_publication

    write_file(
        paths["quarantine"] / "original.parquet",
        b"original quarantine",
    )

    shutil.copytree(
        paths["quarantine"],
        paths["backup"] / "quarantine",
    )

    create_recovery_journal(
        paths,
        partition_existed=False,
    )

    partition = paths["silver"] / PARTITION

    write_file(
        partition / "new.parquet",
        b"new partition",
    )

    publication.recover_pending_publication()

    assert not partition.exists()
    assert not paths["backup"].exists()

    assert (
        paths["quarantine"] / "original.parquet"
    ).read_bytes() == b"original quarantine"


def test_recovery_preserves_unaffected_partition(
    isolated_publication,
):
    paths = isolated_publication

    unaffected = (
        paths["silver"]
        / "event_date=2026-11-01"
        / "unchanged.parquet"
    )

    write_file(unaffected, b"unchanged silver")

    create_interrupted_publication(paths)

    publication.recover_pending_publication()

    assert unaffected.read_bytes() == b"unchanged silver"


def test_repeated_recovery_is_idempotent(
    isolated_publication,
):
    paths = isolated_publication

    create_interrupted_publication(paths)

    publication.recover_pending_publication()
    publication.recover_pending_publication()

    assert (
        paths["silver"]
        / PARTITION
        / "original.parquet"
    ).read_bytes() == b"original silver"

    assert not paths["backup"].exists()


def test_incomplete_backup_without_journal(
    isolated_publication,
):
    paths = isolated_publication

    original = (
        paths["silver"]
        / PARTITION
        / "original.parquet"
    )

    write_file(original, b"original silver")

    # Simulate a crash while preparing backup,
    # before publication was allowed to start.
    write_file(
        paths["backup"] / "partial-backup",
        b"incomplete backup",
    )

    publication.recover_pending_publication()

    assert original.read_bytes() == b"original silver"
    assert not paths["backup"].exists()

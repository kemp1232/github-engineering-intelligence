
import pytest

from github_engineering_intelligence.loading import (
    partition_scanner as scanner,
)


@pytest.fixture
def silver_path(tmp_path, monkeypatch):
    path = tmp_path / "silver" / "events"

    path.mkdir(parents=True)

    (path / "_SUCCESS").touch()

    monkeypatch.setattr(
        scanner,
        "SILVER_PATH",
        path,
    )

    return path


@pytest.fixture
def partition(silver_path):
    path = silver_path / "event_date=2026-11-01"

    path.mkdir()

    (path / "part-001.parquet").write_bytes(
        b"sample-event-data-1"
    )

    (path / "part-002.parquet").write_bytes(
        b"sample-event-data-2"
    )

    return path


def test_scan_partitions(partition):
    result = scanner.scan_partitions()

    assert set(result) == {"2026-11-01"}

    metadata = result["2026-11-01"]

    assert metadata["file_count"] == 2
    assert metadata["file_size_bytes"] == 38
    assert len(metadata["content_hash"]) == 64


def test_fingerprint_is_deterministic(partition):
    first = scanner.fingerprint_partition(partition)

    second = scanner.fingerprint_partition(partition)

    assert first == second


def test_content_change_detected(partition):
    before = scanner.fingerprint_partition(partition)

    (partition / "part-001.parquet").write_bytes(
        b"modified-event-data"
    )

    after = scanner.fingerprint_partition(partition)

    assert before["content_hash"] != after["content_hash"]

    # Content changes without changing file size.
    assert (
        before["file_size_bytes"]
        == after["file_size_bytes"]
    )


def test_added_file_detected(partition):
    before = scanner.fingerprint_partition(partition)

    (partition / "part-003.parquet").write_bytes(
        b"new-event-data"
    )

    after = scanner.fingerprint_partition(partition)

    assert before["content_hash"] != after["content_hash"]
    assert after["file_count"] == 3


def test_removed_file_detected(partition):
    before = scanner.fingerprint_partition(partition)

    (partition / "part-001.parquet").unlink()

    after = scanner.fingerprint_partition(partition)

    assert before["content_hash"] != after["content_hash"]
    assert after["file_count"] == 1


def test_renamed_file_detected(partition):
    before = scanner.fingerprint_partition(partition)

    (partition / "part-001.parquet").rename(
        partition / "part-renamed.parquet"
    )

    after = scanner.fingerprint_partition(partition)

    assert before["content_hash"] != after["content_hash"]

    assert before["file_count"] == after["file_count"]

    assert (
        before["file_size_bytes"]
        == after["file_size_bytes"]
    )


def test_non_parquet_files_ignored(partition):
    before = scanner.fingerprint_partition(partition)

    (partition / "notes.txt").write_text(
        "not a parquet file"
    )

    after = scanner.fingerprint_partition(partition)

    assert before == after


def test_multiple_partitions(silver_path, partition):
    second = silver_path / "event_date=2026-11-02"

    second.mkdir()

    (second / "part-001.parquet").write_bytes(
        b"second-partition"
    )

    result = scanner.scan_partitions()

    assert set(result) == {
        "2026-11-01",
        "2026-11-02",
    }

    assert result["2026-11-01"]["file_count"] == 2
    assert result["2026-11-02"]["file_count"] == 1


def test_missing_silver_directory(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        scanner,
        "SILVER_PATH",
        tmp_path / "missing",
    )

    with pytest.raises(
        RuntimeError,
        match="Silver dataset not found",
    ):
        scanner.scan_partitions()


def test_missing_success_marker(silver_path):
    (silver_path / "_SUCCESS").unlink()

    with pytest.raises(
        RuntimeError,
        match="no success marker",
    ):
        scanner.scan_partitions()


def test_empty_dataset(silver_path):
    with pytest.raises(
        RuntimeError,
        match="No Silver partitions found",
    ):
        scanner.scan_partitions()


def test_empty_partition(silver_path):
    path = silver_path / "event_date=2026-11-01"

    path.mkdir()

    with pytest.raises(
        RuntimeError,
        match="No Parquet files found",
    ):
        scanner.scan_partitions()


def test_invalid_partition_date(silver_path):
    path = silver_path / "event_date=invalid-date"

    path.mkdir()

    with pytest.raises(
        RuntimeError,
        match="Invalid partition date",
    ):
        scanner.scan_partitions()

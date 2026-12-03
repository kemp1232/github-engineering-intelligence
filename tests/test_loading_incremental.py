
from unittest.mock import MagicMock

import pytest

from github_engineering_intelligence.loading import (
    incremental as loader,
)


DATE_1 = "2026-11-01"
DATE_2 = "2026-11-02"

METADATA_1 = {
    "content_hash": "hash-1",
    "file_count": 4,
    "file_size_bytes": 1000,
}

METADATA_2 = {
    "content_hash": "hash-2",
    "file_count": 4,
    "file_size_bytes": 2000,
}


def checkpoint(metadata, row_count):
    return {
        **metadata,
        "row_count": row_count,
        "schema_version": loader.manifest.SCHEMA_VERSION,
        "loaded_at": "2026-12-03T00:00:00+00:00",
    }


@pytest.fixture
def pipeline(monkeypatch):
    current = {
        DATE_1: METADATA_1.copy(),
        DATE_2: METADATA_2.copy(),
    }

    loaded = {
        DATE_1: checkpoint(METADATA_1, 100),
        DATE_2: checkpoint(METADATA_2, 200),
    }

    client = MagicMock()

    client.command.return_value = 200

    mocks = {
        "initialize": MagicMock(),
        "scan": MagicMock(return_value=current),
        "loaded": MagicMock(return_value=loaded),
        "create_client": MagicMock(return_value=client),
        "target_counts": MagicMock(
            return_value={
                DATE_1: 100,
                DATE_2: 200,
            }
        ),
        "clear": MagicMock(),
        "stage": MagicMock(),
        "publish": MagicMock(),
        "verify": MagicMock(),
    }

    monkeypatch.setattr(
        loader.manifest,
        "initialize_manifest",
        mocks["initialize"],
    )

    monkeypatch.setattr(
        loader.manifest,
        "get_loaded_partitions",
        mocks["loaded"],
    )

    monkeypatch.setattr(
        loader,
        "scan_partitions",
        mocks["scan"],
    )

    monkeypatch.setattr(
        loader,
        "create_client",
        mocks["create_client"],
    )

    monkeypatch.setattr(
        loader,
        "get_target_partition_counts",
        mocks["target_counts"],
    )

    monkeypatch.setattr(
        loader,
        "clear_staging",
        mocks["clear"],
    )

    monkeypatch.setattr(
        loader,
        "stage_partition",
        mocks["stage"],
    )

    monkeypatch.setattr(
        loader,
        "publish_partition",
        mocks["publish"],
    )

    monkeypatch.setattr(
        loader,
        "verify_final_state",
        mocks["verify"],
    )

    return {
        **mocks,
        "client": client,
        "current": current,
        "checkpoints": loaded,
    }


def test_unchanged_partitions_are_skipped(pipeline):
    loader.main()

    pipeline["stage"].assert_not_called()
    pipeline["publish"].assert_not_called()

    pipeline["clear"].assert_called_once_with(
        pipeline["client"]
    )

    pipeline["verify"].assert_called_once()

    pipeline["client"].close.assert_called_once()


def test_new_partition_is_loaded(pipeline):
    del pipeline["checkpoints"][DATE_2]

    pipeline["target_counts"].return_value = {
        DATE_1: 100,
    }

    loader.main()

    pipeline["stage"].assert_called_once_with(
        pipeline["client"],
        DATE_2,
    )

    pipeline["publish"].assert_called_once_with(
        pipeline["client"],
        DATE_2,
        METADATA_2,
        200,
    )


def test_modified_partition_is_reloaded(pipeline):
    pipeline["current"][DATE_2]["content_hash"] = (
        "modified-hash"
    )

    loader.main()

    pipeline["stage"].assert_called_once_with(
        pipeline["client"],
        DATE_2,
    )

    pipeline["publish"].assert_called_once_with(
        pipeline["client"],
        DATE_2,
        pipeline["current"][DATE_2],
        200,
    )


def test_missing_destination_partition_is_repaired(
    pipeline,
):
    pipeline["target_counts"].return_value = {
        DATE_1: 100,
    }

    loader.main()

    pipeline["stage"].assert_called_once_with(
        pipeline["client"],
        DATE_2,
    )

    pipeline["publish"].assert_called_once()


def test_incorrect_destination_count_is_repaired(
    pipeline,
):
    pipeline["target_counts"].return_value = {
        DATE_1: 100,
        DATE_2: 150,
    }

    loader.main()

    pipeline["stage"].assert_called_once_with(
        pipeline["client"],
        DATE_2,
    )

    pipeline["publish"].assert_called_once()


def test_removed_source_partition_is_rejected(
    pipeline,
):
    del pipeline["current"][DATE_2]

    with pytest.raises(
        RuntimeError,
        match="Removed Silver partitions",
    ):
        loader.main()

    pipeline["create_client"].assert_not_called()
    pipeline["stage"].assert_not_called()
    pipeline["publish"].assert_not_called()


def test_unexpected_target_partition_is_rejected(
    pipeline,
):
    pipeline["target_counts"].return_value = {
        DATE_1: 100,
        DATE_2: 200,
        "2026-11-03": 300,
    }

    with pytest.raises(
        RuntimeError,
        match="Unexpected target partitions",
    ):
        loader.main()

    pipeline["stage"].assert_not_called()
    pipeline["publish"].assert_not_called()

    pipeline["client"].close.assert_called_once()


def test_staging_failure_triggers_cleanup(pipeline):
    pipeline["current"][DATE_2]["content_hash"] = (
        "modified-hash"
    )

    pipeline["stage"].side_effect = RuntimeError(
        "Simulated staging failure"
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated staging failure",
    ):
        loader.main()

    pipeline["publish"].assert_not_called()

    assert pipeline["clear"].call_count == 3

    pipeline["verify"].assert_not_called()

    pipeline["client"].close.assert_called_once()


def test_publication_failure_triggers_cleanup(
    pipeline,
):
    pipeline["current"][DATE_2]["content_hash"] = (
        "modified-hash"
    )

    pipeline["publish"].side_effect = RuntimeError(
        "Simulated publication failure"
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated publication failure",
    ):
        loader.main()

    pipeline["stage"].assert_called_once()

    assert pipeline["clear"].call_count == 3

    pipeline["verify"].assert_not_called()

    pipeline["client"].close.assert_called_once()


def test_source_change_during_loading_is_rejected(
    pipeline,
):
    pipeline["current"][DATE_2]["content_hash"] = (
        "modified-hash"
    )

    changed = {
        **pipeline["current"],
        DATE_2: {
            **pipeline["current"][DATE_2],
            "content_hash": "changed-again",
        },
    }

    pipeline["scan"].side_effect = [
        pipeline["current"],
        changed,
    ]

    with pytest.raises(
        RuntimeError,
        match="Silver changed during loading",
    ):
        loader.main()

    pipeline["stage"].assert_not_called()
    pipeline["publish"].assert_not_called()

    pipeline["client"].close.assert_called_once()


def test_final_verification_failure_closes_client(
    pipeline,
):
    pipeline["verify"].side_effect = RuntimeError(
        "Final verification failed"
    )

    with pytest.raises(
        RuntimeError,
        match="Final verification failed",
    ):
        loader.main()

    pipeline["client"].close.assert_called_once()

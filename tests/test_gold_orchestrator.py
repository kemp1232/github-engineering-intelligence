import importlib.util
import subprocess

from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location(
    "plan_gold_refresh",
    PROJECT_ROOT / "scripts/plan_gold_refresh.py",
)

gold = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gold)


@pytest.fixture
def baseline():

    return {
        "checkpoint_version": 2,
        "model_fingerprint": "model-v1",
        "coverage_fingerprint": "coverage-v1",
        "partitions": {
            "2026-11-01": {
                "content_hash": "hash-1",
                "row_count": 48932,
                "schema_version": 1,
            },
        },
    }


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):

    monkeypatch.setattr(
        gold,
        "CHECKPOINT_PATH",
        tmp_path / "gold_checkpoint.json",
    )

    monkeypatch.setattr(
        gold,
        "REFRESH_MARKER_PATH",
        tmp_path / "gold_refresh_in_progress.json",
    )


def test_synchronization_runs_before_refresh(
    monkeypatch,
):

    calls = []

    def synchronize():

        calls.append("sync")

        return {
            "status": "unchanged",
            "published": False,
        }

    monkeypatch.setattr(
        gold,
        "synchronize_coverage",
        synchronize,
    )

    monkeypatch.setattr(
        gold,
        "execute_refresh",
        lambda: calls.append("refresh"),
    )

    gold.run_synchronized_refresh()

    assert calls == ["sync", "refresh"]


def test_bootstrap_synchronizes_coverage_first(
    monkeypatch,
):

    calls = []

    def synchronize():

        calls.append("sync")

        return {
            "status": "unchanged",
            "published": False,
        }

    monkeypatch.setattr(
        gold,
        "synchronize_coverage",
        synchronize,
    )

    monkeypatch.setattr(
        gold,
        "bootstrap",
        lambda: calls.append("bootstrap"),
    )

    gold.run_synchronized_refresh(
        full_refresh=True
    )

    assert calls == ["sync", "bootstrap"]


def test_sync_failure_prevents_refresh(
    baseline,
    monkeypatch,
):

    gold.save_checkpoint(baseline)

    original = gold.CHECKPOINT_PATH.read_bytes()

    synchronize = Mock(
        side_effect=RuntimeError("Sync failed")
    )

    execute = Mock()

    monkeypatch.setattr(
        gold,
        "synchronize_coverage",
        synchronize,
    )

    monkeypatch.setattr(
        gold,
        "execute_refresh",
        execute,
    )

    with pytest.raises(
        RuntimeError,
        match="Sync failed",
    ):

        gold.run_synchronized_refresh()

    execute.assert_not_called()

    assert gold.REFRESH_MARKER_PATH.exists()

    assert gold.CHECKPOINT_PATH.read_bytes() == original


def test_coverage_only_refresh_execution(
    baseline,
    monkeypatch,
):

    gold.save_checkpoint(baseline)

    current = deepcopy(baseline)

    current["coverage_fingerprint"] = "coverage-v2"

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: current,
    )

    calls = []

    def fake_dbt(*args):

        assert gold.REFRESH_MARKER_PATH.exists()

        calls.append(args)

    monkeypatch.setattr(
        gold,
        "run_dbt",
        fake_dbt,
    )

    gold.execute_refresh()

    assert calls == [
        (
            "test",
            "--select",
            "source:silver.archive_coverage",
            "--exclude",
            "weekly_coverage_reconciliation",
        ),
        (
            "run",
            "--select",
            "mart_weekly_coverage",
            "mart_contributor_retention",
        ),
        ("test",),
    ]

    checkpoint = gold.read_checkpoint()

    assert checkpoint["coverage_fingerprint"] == (
        "coverage-v2"
    )

    assert checkpoint["partitions"] == (
        baseline["partitions"]
    )

    assert not gold.REFRESH_MARKER_PATH.exists()


@pytest.mark.parametrize(
    "failure_step",
    [1, 2, 3],
)
def test_coverage_only_failure_preserves_checkpoint(
    baseline,
    monkeypatch,
    failure_step,
):

    gold.save_checkpoint(baseline)

    original = gold.CHECKPOINT_PATH.read_bytes()

    current = deepcopy(baseline)

    current["coverage_fingerprint"] = "coverage-v2"

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: current,
    )

    calls = []

    def fail_dbt(*args):

        calls.append(args)

        if len(calls) == failure_step:

            raise subprocess.CalledProcessError(
                1,
                list(args),
            )

    monkeypatch.setattr(
        gold,
        "run_dbt",
        fail_dbt,
    )

    with pytest.raises(subprocess.CalledProcessError):

        gold.execute_refresh()

    assert len(calls) == failure_step

    assert gold.REFRESH_MARKER_PATH.exists()

    assert gold.CHECKPOINT_PATH.read_bytes() == original


def test_partition_and_coverage_changes_are_incremental(
    baseline,
):

    current = deepcopy(baseline)

    current["coverage_fingerprint"] = "coverage-v2"

    current["partitions"]["2026-11-02"] = {
        "content_hash": "hash-2",
        "row_count": 5000,
        "schema_version": 1,
    }

    plan = gold.plan_refresh(current, baseline)

    assert plan["strategy"] == "incremental_candidate"

    assert plan["coverage_changed"] is True

    assert plan["new"] == ["2026-11-02"]


def test_model_changes_take_priority_over_coverage(
    baseline,
):

    current = deepcopy(baseline)

    current["model_fingerprint"] = "model-v2"

    current["coverage_fingerprint"] = "coverage-v2"

    plan = gold.plan_refresh(current, baseline)

    assert plan["strategy"] == "full_rebuild"

    assert plan["coverage_changed"] is True
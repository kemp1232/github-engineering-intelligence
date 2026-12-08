import importlib.util
import subprocess
import json

from copy import deepcopy
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]

SCRIPT_PATH = (
    PROJECT_ROOT / "scripts/plan_gold_refresh.py"
)

spec = importlib.util.spec_from_file_location(
    "plan_gold_refresh",
    SCRIPT_PATH,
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
            "2026-11-02": {
                "content_hash": "hash-2",
                "row_count": 47124,
                "schema_version": 1,
            },
        },
    }


@pytest.fixture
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


def test_missing_checkpoint_requires_full_rebuild(
    baseline,
):

    plan = gold.plan_refresh(baseline, None)

    assert plan["strategy"] == "full_rebuild"

    assert plan["new"] == [
        "2026-11-01",
        "2026-11-02",
    ]


def test_unchanged_source_requires_no_refresh(
    baseline,
):

    plan = gold.plan_refresh(
        baseline,
        deepcopy(baseline),
    )

    assert plan["strategy"] == "no_refresh"
    assert plan["modified"] == []
    assert plan["coverage_changed"] is False
    assert len(plan["unchanged"]) == 2


def test_new_partition_is_incremental_candidate(
    baseline,
):

    current = deepcopy(baseline)

    current["partitions"]["2026-11-03"] = {
        "content_hash": "hash-3",
        "row_count": 5000,
        "schema_version": 1,
    }

    plan = gold.plan_refresh(current, baseline)

    assert plan["strategy"] == "incremental_candidate"
    assert plan["new"] == ["2026-11-03"]


def test_modified_partition_is_incremental_candidate(
    baseline,
):

    current = deepcopy(baseline)

    current["partitions"]["2026-11-02"][
        "content_hash"
    ] = "modified-hash"

    plan = gold.plan_refresh(current, baseline)

    assert plan["strategy"] == "incremental_candidate"
    assert plan["modified"] == ["2026-11-02"]
    assert plan["unchanged"] == ["2026-11-01"]


def test_removed_partition_requires_full_rebuild(
    baseline,
):

    current = deepcopy(baseline)

    del current["partitions"]["2026-11-02"]

    plan = gold.plan_refresh(current, baseline)

    assert plan["strategy"] == "full_rebuild"
    assert plan["removed"] == ["2026-11-02"]


def test_model_change_requires_full_rebuild(
    baseline,
):

    current = deepcopy(baseline)

    current["model_fingerprint"] = "model-v2"

    plan = gold.plan_refresh(current, baseline)

    assert plan["strategy"] == "full_rebuild"

    assert plan["reason"] == (
        "dbt project files changed"
    )


def test_checkpoint_roundtrip(
    baseline,
    isolated_paths,
):

    gold.save_checkpoint(baseline)

    checkpoint = gold.read_checkpoint()

    assert checkpoint["partitions"] == (
        baseline["partitions"]
    )

    assert checkpoint["model_fingerprint"] == (
        baseline["model_fingerprint"]
    )

    assert checkpoint["coverage_fingerprint"] == (
        baseline["coverage_fingerprint"]
    )

    assert "completed_at" in checkpoint


def test_no_refresh_does_not_execute_dbt(
    baseline,
    isolated_paths,
    monkeypatch,
):

    gold.save_checkpoint(baseline)

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: baseline,
    )

    calls = []

    monkeypatch.setattr(
        gold,
        "run_dbt",
        lambda *args: calls.append(args),
    )

    gold.execute_refresh()

    assert calls == []

    assert not gold.REFRESH_MARKER_PATH.exists()


def test_bootstrap_saves_checkpoint_after_success(
    baseline,
    isolated_paths,
    monkeypatch,
):

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: baseline,
    )

    calls = []

    def fake_dbt(*args):

        assert gold.REFRESH_MARKER_PATH.exists()

        calls.append(args)

    monkeypatch.setattr(gold, "run_dbt", fake_dbt)

    gold.bootstrap()

    assert calls == [
        ("build", "--full-refresh"),
    ]

    assert gold.CHECKPOINT_PATH.exists()

    assert not gold.REFRESH_MARKER_PATH.exists()


def test_failed_bootstrap_preserves_checkpoint(
    baseline,
    isolated_paths,
    monkeypatch,
):

    gold.save_checkpoint(baseline)

    original = gold.CHECKPOINT_PATH.read_bytes()

    current = deepcopy(baseline)

    current["model_fingerprint"] = "model-v2"

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: current,
    )

    def fail_dbt(*args):

        raise subprocess.CalledProcessError(
            1,
            list(args),
        )

    monkeypatch.setattr(gold, "run_dbt", fail_dbt)

    with pytest.raises(subprocess.CalledProcessError):

        gold.bootstrap()

    assert gold.REFRESH_MARKER_PATH.exists()

    assert gold.CHECKPOINT_PATH.read_bytes() == original


def test_unfinished_refresh_triggers_recovery(
    baseline,
    isolated_paths,
    monkeypatch,
):

    gold.mark_refresh_started(
        baseline,
        "incremental",
    )

    calls = []

    monkeypatch.setattr(
        gold,
        "bootstrap",
        lambda: calls.append("bootstrap"),
    )

    gold.execute_refresh()

    assert calls == ["bootstrap"]


def test_source_change_during_build_blocks_checkpoint(
    baseline,
    isolated_paths,
    monkeypatch,
):

    gold.save_checkpoint(baseline)

    original = gold.CHECKPOINT_PATH.read_bytes()

    changed = deepcopy(baseline)

    changed["partitions"]["2026-11-02"][
        "content_hash"
    ] = "new-hash"

    states = iter([baseline, changed])

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: next(states),
    )

    monkeypatch.setattr(
        gold,
        "run_dbt",
        lambda *args: None,
    )

    with pytest.raises(RuntimeError, match="changed"):

        gold.bootstrap()

    assert gold.REFRESH_MARKER_PATH.exists()

    assert gold.CHECKPOINT_PATH.read_bytes() == original


def test_incremental_refresh_execution(
    baseline,
    isolated_paths,
    monkeypatch,
):

    gold.save_checkpoint(baseline)

    current = deepcopy(baseline)

    current["partitions"]["2026-11-02"][
        "row_count"
    ] = 51232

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

    monkeypatch.setattr(gold, "run_dbt", fake_dbt)

    gold.execute_refresh()

    assert len(calls) == 5

    assert calls[0] == (
        "test",
        "--select",
        "source:silver.github_events",
        "source:silver.archive_coverage",
        "--exclude",
        "weekly_coverage_reconciliation",
    )

    assert calls[1][:4] == (
        "run",
        "--select",
        "mart_repository_daily",
        "mart_contributor_daily",
    )

    assert json.loads(calls[1][-1]) == {
        "affected_dates": ["2026-11-02"],
    }

    assert calls[2] == (
        "run",
        "--select",
        "mart_pr_lifecycle",
        "mart_issue_lifecycle",
    )

    assert calls[3] == (
        "run",
        "--select",
        "mart_contributor_weekly",
        "mart_weekly_coverage",
        "mart_contributor_retention",
    )

    assert calls[4] == ("test",)

    checkpoint = gold.read_checkpoint()

    assert checkpoint["partitions"] == current["partitions"]

    assert checkpoint["coverage_fingerprint"] == (
        "coverage-v2"
    )

    assert not gold.REFRESH_MARKER_PATH.exists()


def test_empty_partition_falls_back_to_full_rebuild(
    baseline,
    isolated_paths,
    monkeypatch,
):

    gold.save_checkpoint(baseline)

    current = deepcopy(baseline)

    current["partitions"]["2026-11-02"][
        "row_count"
    ] = 0

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: current,
    )

    calls = []

    monkeypatch.setattr(
        gold,
        "bootstrap",
        lambda: calls.append("bootstrap"),
    )

    gold.execute_refresh()

    assert calls == ["bootstrap"]


@pytest.mark.parametrize(
    "failure_step",
    [1, 2, 3, 4, 5],
)
def test_incremental_failure_preserves_checkpoint(
    baseline,
    isolated_paths,
    monkeypatch,
    failure_step,
):

    gold.save_checkpoint(baseline)

    original = gold.CHECKPOINT_PATH.read_bytes()

    current = deepcopy(baseline)

    current["partitions"]["2026-11-02"][
        "row_count"
    ] = 51232

    monkeypatch.setattr(
        gold,
        "get_current_state",
        lambda: current,
    )

    calls = []

    def fail_at_step(*args):

        calls.append(args)

        if len(calls) == failure_step:

            raise subprocess.CalledProcessError(
                1,
                list(args),
            )

    monkeypatch.setattr(
        gold,
        "run_dbt",
        fail_at_step,
    )

    with pytest.raises(subprocess.CalledProcessError):

        gold.execute_refresh()

    assert len(calls) == failure_step

    assert gold.REFRESH_MARKER_PATH.exists()

    assert gold.CHECKPOINT_PATH.read_bytes() == original
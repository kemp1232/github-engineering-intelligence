import importlib.util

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
        },
    }


def test_legacy_checkpoint_requires_rebuild(baseline):

    previous = deepcopy(baseline)

    previous["checkpoint_version"] = 1

    del previous["coverage_fingerprint"]

    plan = gold.plan_refresh(baseline, previous)

    assert plan["strategy"] == "full_rebuild"

    assert plan["reason"] == (
        "Gold checkpoint version changed"
    )

    assert plan["coverage_changed"] is True


def test_coverage_only_change_requires_targeted_refresh(
    baseline,
):

    current = deepcopy(baseline)

    current["coverage_fingerprint"] = "coverage-v2"

    plan = gold.plan_refresh(current, baseline)

    assert plan["strategy"] == "coverage_only"

    assert plan["reason"] == "Archive coverage changed"

    assert plan["coverage_changed"] is True

    assert plan["new"] == []
    assert plan["modified"] == []


def test_unchanged_coverage_requires_no_refresh(
    baseline,
):

    plan = gold.plan_refresh(
        baseline,
        deepcopy(baseline),
    )

    assert plan["strategy"] == "no_refresh"

    assert plan["coverage_changed"] is False


def test_coverage_checkpoint_roundtrip(
    baseline,
    tmp_path,
    monkeypatch,
):

    monkeypatch.setattr(
        gold,
        "CHECKPOINT_PATH",
        tmp_path / "gold_checkpoint.json",
    )

    gold.save_checkpoint(baseline)

    checkpoint = gold.read_checkpoint()

    assert checkpoint["checkpoint_version"] == 2

    assert checkpoint["coverage_fingerprint"] == (
        "coverage-v1"
    )

    assert checkpoint["partitions"] == (
        baseline["partitions"]
    )


def test_missing_coverage_fingerprint_is_rejected(
    baseline,
    tmp_path,
    monkeypatch,
):

    monkeypatch.setattr(
        gold,
        "CHECKPOINT_PATH",
        tmp_path / "gold_checkpoint.json",
    )

    invalid = deepcopy(baseline)

    del invalid["coverage_fingerprint"]

    gold.save_checkpoint(invalid)

    with pytest.raises(
        RuntimeError,
        match="missing its coverage fingerprint",
    ):

        gold.read_checkpoint()


def test_current_state_includes_coverage(
    baseline,
    monkeypatch,
):

    monkeypatch.setattr(
        gold,
        "get_model_fingerprint",
        lambda: baseline["model_fingerprint"],
    )

    monkeypatch.setattr(
        gold,
        "get_published_coverage_fingerprint",
        lambda: baseline["coverage_fingerprint"],
    )

    monkeypatch.setattr(
        gold,
        "get_source_snapshot",
        lambda: baseline["partitions"],
    )

    assert gold.get_current_state() == baseline


def test_coverage_change_during_build_blocks_checkpoint(
    baseline,
    tmp_path,
    monkeypatch,
):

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

    gold.save_checkpoint(baseline)

    original = gold.CHECKPOINT_PATH.read_bytes()

    changed = deepcopy(baseline)

    changed["coverage_fingerprint"] = "coverage-v2"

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
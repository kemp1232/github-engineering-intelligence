from __future__ import annotations

from github_engineering_intelligence.gold.planner import GoldSourceState, plan_refresh


def part(version=1, rows=10, sha="a"):
    return {"version": version, "row_count": rows, "content_hash": sha}


def state(parts, model="m", coverage="c", schema=1):
    return GoldSourceState(schema, model, coverage, dict(parts))


BASE = {"2026-11-01": part(), "2026-11-02": part()}


def test_missing_previous_full():
    plan = plan_refresh(state(BASE), None)
    assert plan.strategy == "full_rebuild"
    assert plan.affected_dates == ["2026-11-01", "2026-11-02"]


def test_unchanged_no_refresh():
    plan = plan_refresh(state(BASE), state(BASE))
    assert plan.strategy == "no_refresh"
    assert plan.affected_dates == []


def test_new_partition_incremental():
    plan = plan_refresh(state({**BASE, "2026-11-03": part()}), state(BASE))
    assert (plan.strategy, plan.affected_dates, plan.new) == (
        "incremental",
        ["2026-11-03"],
        ["2026-11-03"],
    )


def test_modified_incremental():
    plan = plan_refresh(state({**BASE, "2026-11-02": part(version=2, sha="b")}), state(BASE))
    assert plan.strategy == "incremental"
    assert plan.modified == ["2026-11-02"]
    assert plan.affected_dates == ["2026-11-02"]


def test_removed_partition_incremental():
    plan = plan_refresh(state({"2026-11-01": part()}), state(BASE))
    assert plan.strategy == "incremental"
    assert plan.removed == ["2026-11-02"]
    assert plan.affected_dates == ["2026-11-02"]


def test_model_change_full():
    plan = plan_refresh(state(BASE, model="m2"), state(BASE))
    assert plan.strategy == "full_rebuild"
    assert plan.affected_dates == sorted(BASE)


def test_state_schema_change_full():
    plan = plan_refresh(state(BASE, schema=2), state(BASE))
    assert plan.strategy == "full_rebuild"
    assert "schema" in plan.reason


def test_coverage_only():
    plan = plan_refresh(state(BASE, coverage="c2"), state(BASE))
    assert plan.strategy == "coverage_only"
    assert plan.affected_dates == []
    assert plan.coverage_changed


def test_partition_and_coverage_incremental():
    plan = plan_refresh(state({**BASE, "2026-11-03": part()}, coverage="c2"), state(BASE))
    assert plan.strategy == "incremental"
    assert plan.coverage_changed


def test_model_priority_over_coverage():
    plan = plan_refresh(state({**BASE, "2026-11-03": part()}, model="x", coverage="y"), state(BASE))
    assert plan.strategy == "full_rebuild"
    assert plan.affected_dates == ["2026-11-01", "2026-11-02", "2026-11-03"]


def test_full_rebuild_includes_removed_dates():
    plan = plan_refresh(state({"2026-11-01": part()}, model="x"), state(BASE))
    assert plan.affected_dates == ["2026-11-01", "2026-11-02"]


def test_from_manifest_roundtrip():
    manifest = {
        "state_schema_version": 1,
        "model_fingerprint": "m",
        "coverage_fingerprint": "c",
        "source": {"silver_partitions": BASE},
    }
    assert plan_refresh(state(BASE), GoldSourceState.from_manifest(manifest)).strategy == (
        "no_refresh"
    )

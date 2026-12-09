"""Gold build over the fixtures: dbt tests, mart contracts, coverage-gated metrics, exporter
envelopes and the golden snapshot (fixtures/snapshot)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from helpers.gold_env import REPO_ROOT, VOLATILE

from github_engineering_intelligence.fixtures import build_fixture_pipeline
from github_engineering_intelligence.gold.exporter import PayloadTooLargeError, _bounded
from github_engineering_intelligence.gold.reader import read_current, read_dataset, read_shard
from github_engineering_intelligence.gold.serialize import ObjectPayload

pytestmark = pytest.mark.integration

GOLDEN = REPO_ROOT / "fixtures" / "snapshot"
DASHBOARDS = (
    "overview",
    "contributors",
    "pull_requests_issues",
    "technology",
    "repository_health",
    "training",
    "pipeline",
)
ENVELOPE_KEYS = {
    "schema_version",
    "dataset",
    "snapshot_version",
    "generated_at",
    "data_range",
    "coverage",
    "definitions",
    "notes",
    "data",
}
MART_COLUMNS = {
    "mart_pr_lifecycle": ["repo_id", "pr_id", "repository", "pr_number", "opened_at"],
    "mart_issue_lifecycle": ["repo_id", "issue_id", "repository", "issue_number", "created_at"],
    "mart_contributor_retention": ["week_start", "previous_week_start", "repo_id"],
    "mart_weekly_coverage": ["week_start", "expected_hours", "ingested_hours"],
}


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic")
    settings, store, meta, result = build_fixture_pipeline(root, kind="synthetic")
    yield store, result
    meta.ex.close()


@pytest.fixture(scope="module")
def events(tmp_path_factory):
    root = tmp_path_factory.mktemp("events")
    settings, store, meta, result = build_fixture_pipeline(root, kind="events")
    yield store, result
    meta.ex.close()


def ds(store, name):
    return json.loads(read_dataset(store, name))


def test_dbt_build_all_tests_pass_on_fixture(events, synthetic):
    for store, result in (events, synthetic):
        assert result.status == "published"
        assert result.dbt["failed"] == 0 and result.dbt["errored"] == 0
        _, manifest = read_current(store)
        assert manifest["checks"]["dbt"]["tests"] >= 200


def test_mart_grains_and_columns_match_contract(synthetic):
    store, _ = synthetic
    _, manifest = read_current(store)
    for mart, prefix in MART_COLUMNS.items():
        names = [c["name"] for c in manifest["datasets"][mart]["schema"]]
        assert names[: len(prefix)] == prefix, mart
    weekly = [c["name"] for c in manifest["datasets"]["mart_weekly_coverage"]["schema"]]
    assert "built_at" in weekly and "published_at" not in weekly


def test_pr_merge_uses_merged_action(events):
    store, _ = events
    data = ds(store, "pull_requests_issues")["data"]
    # The fixture merges PRs (closed + merged=true) and closes then reopens another one.
    assert data["pr_status"]["merged"] >= 1
    assert sum(d["pr_closed_events"] for d in data["daily"]) >= 1
    assert data["pr_status"]["closed"] == 0  # the closed PR was reopened afterwards
    assert sum(d["prs_merged"] for d in data["daily"]) == data["pr_status"]["merged"]


def test_retention_null_when_partial_week(events, synthetic):
    store, _ = events
    for week in ds(store, "contributors")["data"]["weekly"]:
        assert week["retention_pct"] is None and week["growth_pct"] is None
        assert week["reporting_status"] != "coverage_eligible"
    store, _ = synthetic
    partial = [
        w for w in ds(store, "contributors")["data"]["weekly"] if w["week_start"] == "2026-11-16"
    ]
    assert partial[0]["coverage_status"] == "partial"
    assert partial[0]["retention_pct"] is None
    assert partial[0]["reporting_status"] == "insufficient_coverage"


def test_retention_present_when_complete_weeks(synthetic):
    store, _ = synthetic
    weeks = {w["week_start"]: w for w in ds(store, "contributors")["data"]["weekly"]}
    second = weeks["2026-11-09"]
    assert second["reporting_status"] == "coverage_eligible"
    assert second["retention_pct"] is not None
    assert 0 <= second["retention_pct"] <= 100


def test_envelopes_match_contract_keys(synthetic):
    store, result = synthetic
    for name in (*DASHBOARDS, "repositories"):
        body = ds(store, name)
        assert set(body) == ENVELOPE_KEYS, name
        assert body["dataset"] == name
        assert body["snapshot_version"] == result.version_id


def test_insufficient_coverage_nulls_not_zero(events, synthetic):
    store, _ = events
    training = ds(store, "training")["data"]
    for candidate in training["repositories"] + training["technologies"]:
        assert candidate["status"] == "insufficient_evidence"
        assert candidate["score"] is None and candidate["rank"] is None
        assert all(v is None for v in candidate["evidence"].values())
        assert all(v is None for v in candidate["components"].values())
    for repo in ds(store, "repository_health")["data"]["repositories"]:
        assert repo["status"] == "insufficient_evidence" and repo["score"] is None
    store, _ = synthetic
    health = {r["repository"]: r for r in ds(store, "repository_health")["data"]["repositories"]}
    assert health["acme/widgets"]["status"] == "insufficient_evidence"
    assert health["acme/widgets"]["score"] is None
    assert health["pytorch/pytorch"]["status"] == "ok"
    training = ds(store, "training")["data"]
    ranked = [c for c in training["repositories"] if c["status"] == "ok"]
    assert ranked and [c["rank"] for c in ranked] == list(range(1, len(ranked) + 1))
    assert training["evaluation_weeks"] == ["2026-11-02", "2026-11-09"]


def test_payload_bounds_enforced(tmp_path):
    path = tmp_path / "x.json"
    path.write_bytes(b"{}" * 10)
    payload = ObjectPayload("overview", "json", path, "0" * 64, 20, 1, [])
    assert _bounded(payload, 20) is payload
    with pytest.raises(PayloadTooLargeError):
        _bounded(payload, 19)


def test_repo_index_top_n_and_shards(synthetic):
    store, _ = synthetic
    _, manifest = read_current(store)
    index = ds(store, "repositories")["data"]
    assert index["limit_applied"] == 5000
    assert len(index["items"]) <= index["limit_applied"]
    assert index["total_repositories_seen"] >= len(index["items"])
    shards = manifest["repo_shards"]
    assert shards["count"] == 64
    for item in index["items"]:
        assert 0 <= item["shard"] < 64
        shard = json.loads(read_shard(store, item["shard"]))
        assert str(item["repo_id"]) in shard["repositories"]


def test_golden_snapshot_matches(synthetic):
    """fixtures/snapshot is the committed contract consumed by the Worker and web runs.
    Build-identity fields are ignored so that code changes that keep the data stable pass;
    regenerate with `gei export-fixture-snapshot --out fixtures/snapshot` otherwise."""
    store, _ = synthetic
    pointer = json.loads((GOLDEN / "gold" / "current.json").read_text())
    golden_manifest = json.loads((GOLDEN / pointer["manifest_key"]).read_text())
    _, manifest = read_current(store)
    assert golden_manifest["coverage"] == manifest["coverage"]
    assert golden_manifest["data_range"] == manifest["data_range"]
    assert sorted(golden_manifest["datasets"]) == sorted(manifest["datasets"])
    for name in (*DASHBOARDS, "repositories"):
        if name == "pipeline":
            continue
        golden = json.loads(Path(GOLDEN / golden_manifest["datasets"][name]["key"]).read_text())
        fresh = ds(store, name)
        strip = lambda b: {k: v for k, v in b.items() if k not in VOLATILE}  # noqa: E731
        assert strip(golden) == strip(fresh), f"{name} differs from fixtures/snapshot"
    for name, ref in golden_manifest["datasets"].items():
        assert ref["row_count"] == manifest["datasets"][name]["row_count"], name

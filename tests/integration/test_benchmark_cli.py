"""`gei benchmark` on a small synthetic fixture: every stage runs, the rerun is a no-op."""

from __future__ import annotations

import json
from datetime import date

import pytest
from conftest import REPO_ROOT

from github_engineering_intelligence.cli import main
from github_engineering_intelligence.fixtures import generate_synthetic

pytestmark = pytest.mark.integration


@pytest.fixture
def bench_env(tmp_path, monkeypatch):
    for name in ("GEI_STORE_BACKEND", "GEI_METADATA_BACKEND", "GEI_FAIL_AT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEI_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("GEI_DUCKDB_MEMORY_LIMIT", "1GB")
    monkeypatch.setenv("GEI_DUCKDB_THREADS", "1")
    monkeypatch.setenv("GEI_FIXED_NOW", "2026-12-01T00:00:00Z")
    monkeypatch.setenv("GEI_BUDGETS_PATH", str(REPO_ROOT / "config" / "budgets.yml"))
    monkeypatch.setenv("GEI_ANALYTICS_PATH", str(REPO_ROOT / "config" / "analytics.yml"))
    monkeypatch.setenv(
        "GEI_TECHNOLOGY_RULES_PATH", str(REPO_ROOT / "config" / "technology_rules.yml")
    )
    monkeypatch.chdir(REPO_ROOT)
    bronze = tmp_path / "bronze"
    generate_synthetic(bronze, start=date(2026, 11, 2), complete_weeks=0, partial_hours=6)
    return tmp_path, bronze


def test_benchmark_measures_every_stage_and_noop(bench_env, capsys):
    tmp_path, bronze = bench_env
    inputs_before = sorted((p.name, p.stat().st_size) for p in bronze.iterdir())
    out = tmp_path / "result.json"
    work = tmp_path / "bench"

    code = main(
        ["benchmark", "--bronze-dir", str(bronze), "--work-dir", str(work), "--out", str(out)]
    )

    assert code == 0, capsys.readouterr().err
    result = json.loads(out.read_text())
    assert result["archives"] == 6
    stages = {s["name"]: s for s in result["stages"]}
    assert list(stages) == ["bronze_ingest", "silver_build", "gold_full_rebuild", "noop_rerun"]
    for stage in stages.values():
        assert stage["exit_code"] == 0
        assert stage["seconds"] > 0
        assert stage["peak_rss_bytes"] > 0
    assert stages["bronze_ingest"]["layers_after"]["bronze"]["objects"] == 6
    assert stages["silver_build"]["layers_after"]["silver"]["bytes"] > 0
    assert stages["gold_full_rebuild"]["output"]["strategy"] == "full_rebuild"
    assert stages["gold_full_rebuild"]["output"]["status"] == "published"
    assert stages["noop_rerun"]["output"]["status"] == "no_op"
    # The no-op rerun writes no new objects.
    assert stages["noop_rerun"]["layers_after"] == stages["gold_full_rebuild"]["layers_after"]
    payloads = result["dashboard_payloads"]
    assert set(payloads["datasets_bytes"]) >= {"overview", "training", "pipeline", "repositories"}
    assert all(size > 0 for size in payloads["datasets_bytes"].values())
    estimates = result["estimates"]
    assert estimates["actions_minutes_per_month"]["value_build_bound"] >= 0
    assert "formula" in estimates["r2_storage_bytes_steady_state"]
    # Input files are read only and the work directory is removed unless --keep.
    assert sorted((p.name, p.stat().st_size) for p in bronze.iterdir()) == inputs_before
    assert not work.exists()


def test_benchmark_refuses_non_empty_work_dir(bench_env, capsys):
    tmp_path, bronze = bench_env
    work = tmp_path / "occupied"
    work.mkdir()
    keep = work / "keep.txt"
    keep.write_text("not ours")

    code = main(["benchmark", "--bronze-dir", str(bronze), "--work-dir", str(work)])

    assert code == 1
    assert "not empty" in capsys.readouterr().err
    assert keep.read_text() == "not ours"


def test_benchmark_rejects_empty_bronze_dir(bench_env, capsys):
    tmp_path, _ = bench_env
    empty = tmp_path / "empty"
    empty.mkdir()

    code = main(["benchmark", "--bronze-dir", str(empty), "--work-dir", str(tmp_path / "w")])

    assert code == 1
    assert "no GH Archive files" in capsys.readouterr().err

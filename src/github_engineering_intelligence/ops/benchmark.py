"""Benchmark helpers: ``measure`` and the ``gei benchmark`` runner.

``run_benchmark`` builds a fresh local store from a directory of GH Archive files and times
each stage in its own child process (``python -m github_engineering_intelligence.cli``), so
every stage reports its own peak RSS (``os.wait4`` covers the child and the dbt subprocess it
waits for) and includes interpreter start-up, like a real CLI invocation:

1. ``bronze_ingest``: ``gei ingest-dir`` (copy, validate, sha256, store, HEAD verify)
2. ``silver_build``: ``gei silver run``
3. ``gold_full_rebuild``: ``gei gold run --force-full`` (dbt build, export, publish)
4. ``noop_rerun``: ``gei pipeline run --mode backfill`` over the same files (expected no-op)

The benchmark never reads or writes outside its own work directory, apart from reading the
input archives and the config files.
"""

from __future__ import annotations

import json
import os
import platform
import resource
import shutil
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any, TypeVar

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.ingestion.bronze import DirectoryArchiveSource
from github_engineering_intelligence.ops.budgets import (
    Budgets,
    estimate_operations,
    load_budgets,
    measure_storage,
)
from github_engineering_intelligence.storage.local import LocalObjectStore

T = TypeVar("T")

STAGES = ("bronze_ingest", "silver_build", "gold_full_rebuild", "noop_rerun")
SCHEDULED_RUNS_PER_MONTH = 120  # every 6 hours, 30 days
METADATA_TABLES = (
    "archives",
    "archive_transformations",
    "silver_partitions",
    "gold_publications",
    "pipeline_runs",
    "pipeline_lock",
    "data_quality_results",
    "storage_usage",
    "coverage_weeks",
)


class BenchmarkError(RuntimeError):
    """A benchmark stage failed or produced an unexpected outcome."""


def peak_rss_bytes() -> int:
    """Peak resident set size of this process (ru_maxrss is KiB on Linux, bytes on macOS)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == "darwin" else peak * 1024)


def _maxrss_to_bytes(value: int) -> int:
    return int(value if sys.platform == "darwin" else value * 1024)


def measure[T](fn: Callable[[], T]) -> tuple[T, float, int]:
    """Run ``fn`` and return (result, wall seconds, process peak RSS bytes after the call).

    The RSS value is the process-wide peak so far, not the delta of ``fn``.
    """
    started = time.perf_counter()
    result = fn()
    return result, round(time.perf_counter() - started, 3), peak_rss_bytes()


@dataclass
class StageResult:
    name: str
    command: list[str]
    exit_code: int
    seconds: float
    peak_rss_bytes: int
    output: dict[str, Any] | None = None
    layers_after: dict[str, dict[str, int]] = field(default_factory=dict)
    metadata_rows_inserted: int = 0


def _run_child(argv: list[str], env: Mapping[str, str], cwd: Path, log: Path) -> tuple[int, int]:
    """Run ``argv`` to completion; return (exit code, peak RSS bytes of it and its children)."""
    with log.open("wb") as handle:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=dict(env), stdout=handle, stderr=subprocess.STDOUT
        )
        _, status, usage = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
    return proc.returncode, _maxrss_to_bytes(usage.ru_maxrss)


def _last_json(log: Path) -> dict[str, Any] | None:
    """The last line of ``log`` that parses as a JSON object (the CLI's summary line)."""
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in reversed(lines):
        text = line.strip()
        if text.startswith("{") and text.endswith("}"):
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    return None


def _metadata_rows(sqlite_path: Path) -> int:
    if not sqlite_path.exists():
        return 0
    con = sqlite3.connect(sqlite_path)
    try:
        existing = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return sum(
            int(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0])
            for t in METADATA_TABLES
            if t in existing
        )
    finally:
        con.close()


def _layers(store: LocalObjectStore) -> dict[str, dict[str, int]]:
    return {
        prefix.rstrip("/"): {"objects": objects, "bytes": size}
        for prefix, (objects, size) in measure_storage(store).items()
    }


def _child_env(settings: Settings, root: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("GEI_", "R2_", "CLOUDFLARE_", "D1_"))
    }
    env.update(
        {
            "GEI_STORE_BACKEND": "local",
            "GEI_METADATA_BACKEND": "sqlite",
            "GEI_LOCAL_ROOT": str(root / "store"),
            "GEI_SQLITE_PATH": str(root / "metadata.db"),
            "GEI_WORK_DIR": str(root / "work"),
            "GEI_DUCKDB_TEMP_DIR": str(root / "duckdb_tmp"),
            "GEI_DUCKDB_MEMORY_LIMIT": settings.duckdb_memory_limit,
            "GEI_DUCKDB_THREADS": str(settings.duckdb_threads),
            "GEI_DUCKDB_MAX_TEMP_SIZE": settings.duckdb_max_temp_size,
            "GEI_BUDGETS_PATH": str(Path(settings.budgets_path).resolve()),
            "GEI_ANALYTICS_PATH": str(Path(settings.analytics_path).resolve()),
            "GEI_TECHNOLOGY_RULES_PATH": str(Path(settings.technology_rules_path).resolve()),
        }
    )
    if settings.fixed_now is not None:
        env["GEI_FIXED_NOW"] = settings.fixed_now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return env


def _version(package: str) -> str | None:
    try:
        return importlib_metadata.version(package)
    except importlib_metadata.PackageNotFoundError:
        return None


def _environment(settings: Settings) -> dict[str, Any]:
    return {
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "duckdb": _version("duckdb"),
        "dbt_duckdb": _version("dbt-duckdb"),
        "duckdb_memory_limit": settings.duckdb_memory_limit,
        "duckdb_threads": settings.duckdb_threads,
        "store": "local filesystem (LocalObjectStore) + SQLite metadata",
    }


def _payload_sizes(store: LocalObjectStore) -> dict[str, Any]:
    from github_engineering_intelligence.gold.reader import read_current

    _, manifest = read_current(store)
    if manifest is None:
        return {}
    datasets = {name: int(ref["size_bytes"]) for name, ref in sorted(manifest["datasets"].items())}
    shards = [
        int(r["size_bytes"]) for r in manifest.get("repo_shards", {}).get("objects", {}).values()
    ]
    state = {
        name: sum(int(ref["size_bytes"]) for ref in months.values())
        for name, months in sorted(manifest.get("state", {}).items())
    }
    return {
        "version_id": manifest["version_id"],
        "datasets_bytes": datasets,
        "state_bytes": state,
        "repo_shards": {
            "count": len(shards),
            "total_bytes": sum(shards),
            "max_bytes": max(shards) if shards else 0,
        },
    }


def estimate_monthly(result: Mapping[str, Any], budgets: Budgets) -> dict[str, Any]:
    """Monthly estimates derived from the measured stages. Every value here is an ESTIMATE;
    the formula used is returned next to it."""
    stages = {s["name"]: s for s in result["stages"]}
    archives = int(result["archives"])
    build_s = sum(
        stages[n]["seconds"] for n in ("bronze_ingest", "silver_build", "gold_full_rebuild")
    )
    noop_s = stages["noop_rerun"]["seconds"]
    layers = stages["gold_full_rebuild"]["layers_after"]
    bronze_per_archive = layers["bronze"]["bytes"] / archives if archives else 0.0
    silver_per_archive = layers["silver"]["bytes"] / archives if archives else 0.0
    gold_bytes = layers["gold"]["bytes"]
    retention = budgets.raw.get("retention", {})
    bronze_days = int(retention.get("bronze_days", 14))
    silver_days = int(retention.get("silver_days", 45))
    keep = int(retention.get("keep_previous_manifests", 3))
    per_run_archives = budgets.max_archives_scheduled
    bronze_steady = bronze_per_archive * 24 * bronze_days
    silver_steady = silver_per_archive * 24 * silver_days
    gold_steady = gold_bytes * (1 + keep)
    gold_objects = stages["gold_full_rebuild"]["layers_after"]["gold"]["objects"]
    ops = estimate_operations(per_run_archives, 2, gold_objects)
    return {
        "actions_minutes_per_month": {
            "value_build_bound": round(SCHEDULED_RUNS_PER_MONTH * build_s / 60, 1),
            "value_noop_bound": round(SCHEDULED_RUNS_PER_MONTH * noop_s / 60, 1),
            "formula": (
                f"{SCHEDULED_RUNS_PER_MONTH} runs x measured seconds / 60; build bound uses "
                "ingest+silver+gold full rebuild of all benchmark archives, no-op bound uses "
                "the no-op rerun; runner setup (checkout, uv sync) and GH Archive downloads "
                "are not included"
            ),
        },
        "r2_storage_bytes_steady_state": {
            "bronze": round(bronze_steady),
            "silver": round(silver_steady),
            "gold": round(gold_steady),
            "total": round(bronze_steady + silver_steady + gold_steady),
            "formula": (
                f"bronze bytes/archive x 24 x bronze_days({bronze_days}) + silver bytes/archive "
                f"x 24 x silver_days({silver_days}) + gold snapshot bytes x (1 + "
                f"keep_previous_manifests({keep})); assumes the benchmark archives' size is "
                "representative of every hour"
            ),
        },
        "r2_operations_per_month": {
            "class_a": ops.class_a * SCHEDULED_RUNS_PER_MONTH,
            "class_b": ops.class_b * SCHEDULED_RUNS_PER_MONTH,
            "formula": (
                f"{SCHEDULED_RUNS_PER_MONTH} x estimate_operations(archives="
                f"{per_run_archives}, partitions=2, gold_objects={gold_objects}); an upper "
                "bound that assumes every Gold object is re-uploaded each run"
            ),
        },
        "d1_rows_written_per_run": {
            "value": ops.d1_rows_written,
            "formula": f"estimate_operations(archives={per_run_archives}, partitions=2).d1_rows",
        },
    }


def run_benchmark(
    settings: Settings,
    bronze_dir: Path,
    work_dir: Path,
    *,
    cwd: Path | None = None,
    python: str = sys.executable,
    keep: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Run the four benchmark stages on a fresh store under ``work_dir`` (must not exist or be
    empty). ``bronze_dir`` is only read. Returns a JSON-serializable result."""
    bronze_dir = Path(bronze_dir).resolve()
    hours = DirectoryArchiveSource(bronze_dir).available_hours()
    if not hours:
        raise BenchmarkError(f"no GH Archive files (YYYY-MM-DD-H.json.gz) in {bronze_dir}")
    budgets = load_budgets(settings.budgets_path)
    if len(hours) > budgets.max_archives_backfill:
        raise BenchmarkError(
            f"{len(hours)} archives exceed max_archives_backfill={budgets.max_archives_backfill}"
        )
    root = Path(work_dir).resolve()
    if root.exists() and any(root.iterdir()):
        raise BenchmarkError(f"{root} is not empty; choose a new --work-dir")
    root.mkdir(parents=True, exist_ok=True)
    cwd = Path(cwd or Path.cwd()).resolve()
    env = _child_env(settings, root)
    store = LocalObjectStore(root / "store")
    sqlite_path = root / "metadata.db"
    base = [python, "-m", "github_engineering_intelligence.cli"]
    n = str(len(hours))
    commands = {
        "bronze_ingest": ["ingest-dir", "--source", str(bronze_dir), "--max-archives", n],
        "silver_build": ["silver", "run"],
        "gold_full_rebuild": ["gold", "run", "--force-full"],
        "noop_rerun": [
            "pipeline", "run", "--mode", "backfill", "--source", str(bronze_dir),
            "--max-archives", n,
        ],
    }  # fmt: skip
    try:
        code, _ = _run_child([*base, "db", "migrate"], env, cwd, root / "migrate.log")
        if code != 0:
            raise BenchmarkError(f"db migrate failed: {(root / 'migrate.log').read_text()[-2000:]}")
        stages: list[StageResult] = []
        for name in STAGES:
            argv = [*base, *commands[name]]
            rows_before = _metadata_rows(sqlite_path)
            log_path = root / f"{name}.log"
            (code, rss), seconds, _ = measure(lambda a=argv, p=log_path: _run_child(a, env, cwd, p))
            stage = StageResult(
                name=name,
                command=["gei", *commands[name]],
                exit_code=code,
                seconds=seconds,
                peak_rss_bytes=rss,
                output=_last_json(log_path),
                layers_after=_layers(store),
                metadata_rows_inserted=_metadata_rows(sqlite_path) - rows_before,
            )
            log(f"{name}: exit {code}, {seconds:.2f} s, peak RSS {rss / 1e6:.0f} MB")
            if code != 0:
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
                raise BenchmarkError(f"stage {name} exited {code}:\n{tail}")
            stages.append(stage)
        noop_status = (stages[-1].output or {}).get("status")
        if noop_status != "no_op":
            raise BenchmarkError(f"no-op rerun ended with status {noop_status!r}, expected no_op")
        result: dict[str, Any] = {
            "archives": len(hours),
            "first_hour": hours[0].strftime("%Y-%m-%dT%H"),
            "last_hour": hours[-1].strftime("%Y-%m-%dT%H"),
            "input_bytes": sum(p.stat().st_size for p in bronze_dir.glob("*.json.gz")),
            "environment": _environment(settings),
            "stages": [asdict(s) for s in stages],
            "total_build_seconds": round(sum(s.seconds for s in stages[:3]), 3),
            "dashboard_payloads": _payload_sizes(store),
        }
        result["estimates"] = estimate_monthly(result, budgets)
        return result
    finally:
        if not keep:
            shutil.rmtree(root, ignore_errors=True)

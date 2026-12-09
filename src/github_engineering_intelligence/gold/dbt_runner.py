"""Run ``dbt build`` (dbt-duckdb) as a subprocess against the per-run DuckDB file."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.gold.fingerprint import DBT_PROJECT_DIR

_DBT_MAIN = "import sys; from dbt.cli.main import cli; sys.argv[0] = 'dbt'; sys.exit(cli())"


class DbtError(RuntimeError):
    pass


@dataclass(frozen=True)
class DbtResult:
    passed: int
    failed: int
    warned: int
    errored: int
    skipped: int
    returncode: int
    results: list[dict[str, Any]] = field(default_factory=list)
    tests: int = 0
    log_tail: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and self.failed == 0 and self.errored == 0

    def summary(self) -> dict[str, int]:
        return {
            "passed": self.passed,
            "failed": self.failed,
            "warned": self.warned,
            "errored": self.errored,
        }


def _parse(run_results: Path, returncode: int, log_tail: str) -> DbtResult:
    data = json.loads(run_results.read_text(encoding="utf-8"))
    counts = {"passed": 0, "failed": 0, "warned": 0, "errored": 0, "skipped": 0}
    results = []
    tests = 0
    for item in data.get("results", []):
        status = str(item.get("status"))
        uid = str(item.get("unique_id"))
        if uid.startswith("test."):
            tests += 1
        if status in ("success", "pass"):
            counts["passed"] += 1
        elif status == "fail":
            counts["failed"] += 1
        elif status == "warn":
            counts["warned"] += 1
        elif status in ("error", "runtime error"):
            counts["errored"] += 1
        else:
            counts["skipped"] += 1
        results.append(
            {
                "unique_id": uid,
                "status": status,
                "failures": item.get("failures"),
                "message": (item.get("message") or "")[:500],
            }
        )
    return DbtResult(
        **counts, returncode=returncode, results=results, tests=tests, log_tail=log_tail
    )


def run_dbt_build(
    db_path: Path,
    target_dir: Path,
    vars: Mapping[str, Any],
    *,
    settings: Settings,
    selector: str | None = None,
    project_dir: Path = DBT_PROJECT_DIR,
    timeout: int = 3600,
) -> DbtResult:
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(
        {
            "GEI_DUCKDB_PATH": str(Path(db_path).resolve()),
            "GEI_DUCKDB_THREADS": str(settings.duckdb_threads),
            "GEI_DUCKDB_MEMORY_LIMIT": settings.duckdb_memory_limit,
            "GEI_DUCKDB_TEMP_DIR": str(Path(settings.duckdb_temp_dir).resolve()),
            "GEI_DUCKDB_MAX_TEMP_SIZE": settings.duckdb_max_temp_size,
            "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
            "DO_NOT_TRACK": "1",
        }
    )
    Path(settings.duckdb_temp_dir).mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-c",
        _DBT_MAIN,
        "build",
        "--project-dir",
        str(project_dir),
        "--profiles-dir",
        str(project_dir),
        "--target-path",
        str(target_dir / "target"),
        "--log-path",
        str(target_dir / "logs"),
        "--vars",
        json.dumps(dict(vars), sort_keys=True),
        "--no-use-colors",
    ]
    if selector:
        command += ["--select", selector]
    completed = subprocess.run(
        command, env=env, capture_output=True, text=True, timeout=timeout, check=False
    )
    tail = (completed.stdout + completed.stderr)[-6000:]
    run_results = target_dir / "target" / "run_results.json"
    if not run_results.exists():
        raise DbtError(f"dbt build did not produce run_results.json:\n{tail}")
    return _parse(run_results, completed.returncode, tail)

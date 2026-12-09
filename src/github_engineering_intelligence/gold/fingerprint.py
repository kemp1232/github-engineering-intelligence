"""Model fingerprint: a change in any Gold definition forces a full rebuild.

Ported from scripts/plan_gold_refresh.py:get_model_fingerprint (70c251c). Inputs: the dbt
project (dbt_project.yml, profiles.yml, models, tests, macros), the analytics config, the
technology rules, the Gold Python sources that shape published data, and the DuckDB and
dbt-duckdb versions.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from importlib import metadata
from pathlib import Path

from github_engineering_intelligence.coverage.verified import coverage_fingerprint

STATE_SCHEMA_VERSION = 1
PACKAGE_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DBT_PROJECT_DIR = PROJECT_ROOT / "dbt"
DBT_SUFFIXES = (".sql", ".yml", ".yaml", ".md")
GOLD_SOURCES = ("exporter.py", "inputs.py", "params.py", "serialize.py", "state.py")

__all__ = ["STATE_SCHEMA_VERSION", "coverage_fingerprint", "model_fingerprint"]


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "unknown"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def model_fingerprint(
    dbt_dir: Path = DBT_PROJECT_DIR,
    config_files: Mapping[str, Path] | None = None,
) -> str:
    """sha256 over the labelled content of every Gold definition file."""
    dbt_dir = Path(dbt_dir)
    entries: list[dict[str, str]] = []
    for name in ("dbt_project.yml", "profiles.yml"):
        entries.append({"path": f"dbt/{name}", "sha256": _sha(dbt_dir / name)})
    for folder in ("models", "tests", "macros"):
        base = dbt_dir / folder
        if not base.is_dir():
            continue
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            if path.suffix in DBT_SUFFIXES:
                rel = path.relative_to(dbt_dir).as_posix()
                entries.append({"path": f"dbt/{rel}", "sha256": _sha(path)})
    for label, path in sorted((config_files or {}).items()):
        entries.append({"path": label, "sha256": _sha(Path(path))})
    for name in GOLD_SOURCES:
        entries.append({"path": f"gold/{name}", "sha256": _sha(PACKAGE_DIR / "gold" / name)})
    entries.append({"path": "version:duckdb", "sha256": _version("duckdb")})
    entries.append({"path": "version:dbt-duckdb", "sha256": _version("dbt-duckdb")})
    entries.append({"path": "state_schema_version", "sha256": str(STATE_SCHEMA_VERSION)})
    payload = json.dumps(sorted(entries, key=lambda e: e["path"]), separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

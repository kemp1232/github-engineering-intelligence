"""Bronze -> Silver -> Gold environments for Gold integration tests."""

from __future__ import annotations

import itertools
import json
import shutil
from datetime import datetime
from pathlib import Path

import duckdb

from github_engineering_intelligence.config import load_settings
from github_engineering_intelligence.fixtures import materialize_events
from github_engineering_intelligence.gold.reader import read_current, read_dataset, read_object
from github_engineering_intelligence.gold.runner import GoldResult, run_gold
from github_engineering_intelligence.ingestion.downloader import archive_filename
from github_engineering_intelligence.metadata.executor import SqliteExecutor
from github_engineering_intelligence.metadata.migrations import apply_migrations
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.storage.local import LocalObjectStore
from helpers.silver_env import SilverEnv

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENTS_DIR = REPO_ROOT / "tests" / "fixtures" / "events"
_runs = itertools.count(1)

# Envelope fields that legitimately differ between two builds of the same content.
VOLATILE = {"generated_at", "snapshot_version", "version_id", "created_at"}


def gold_settings(root: Path, **extra: str):
    return load_settings(
        {
            "GEI_LOCAL_ROOT": str(root / "store"),
            "GEI_SQLITE_PATH": str(root / "metadata.db"),
            "GEI_DUCKDB_TEMP_DIR": str(root / "duck_tmp"),
            "GEI_WORK_DIR": str(root / "work"),
            "GEI_DUCKDB_MEMORY_LIMIT": "1GB",
            "GEI_DUCKDB_THREADS": "1",
            "GEI_BUDGETS_PATH": str(REPO_ROOT / "config" / "budgets.yml"),
            "GEI_ANALYTICS_PATH": str(REPO_ROOT / "config" / "analytics.yml"),
            "GEI_TECHNOLOGY_RULES_PATH": str(REPO_ROOT / "config" / "technology_rules.yml"),
            **extra,
        }
    )


class GoldEnv(SilverEnv):
    def __init__(self, root: Path, clock) -> None:
        settings = gold_settings(root)
        self.executor = SqliteExecutor(settings.sqlite_path)
        apply_migrations(self.executor)
        super().__init__(
            settings,
            LocalObjectStore(settings.local_root),
            MetadataStore(self.executor, clock),
            root / "source",
        )
        self.staging = root / "events_staging"
        materialize_events(EVENTS_DIR, self.staging)

    def add_fixture(self, hour: datetime) -> None:
        name = archive_filename(hour)
        self.source_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.staging / name, self.source_dir / name)
        self.ingest(hour)

    def gold(self, **kwargs) -> GoldResult:
        return run_gold(
            self.settings,
            self.store,
            self.meta,
            run_id=kwargs.pop("run_id", f"gold-{next(_runs)}"),
            log=lambda s: None,
            **kwargs,
        )

    def pointer_version(self) -> str | None:
        pointer, _ = read_current(self.store)
        return pointer.version_id if pointer else None

    def object_keys(self) -> set[str]:
        return {info.key for info in self.store.list("gold/")}

    def dataset(self, name: str) -> dict:
        return json.loads(read_dataset(self.store, name))

    def manifest(self) -> dict:
        return read_current(self.store)[1]

    def parquet_rows(self, ref: dict) -> list[tuple]:
        path = self.settings.work_dir / "cmp" / ref["key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(read_object(self.store, ref))
        con = duckdb.connect()
        try:
            return sorted(
                con.execute(f"SELECT * FROM read_parquet('{path}')").fetchall(),
                key=repr,
            )
        finally:
            con.close()

    def comparable(self) -> dict:
        """Everything a reader sees, minus build-identity fields, for equivalence checks."""
        manifest = self.manifest()
        out: dict = {"data_range": manifest["data_range"], "coverage": manifest["coverage"]}
        for name, months in sorted(manifest["state"].items()):
            rows = []
            for ref in months.values():
                rows.extend(self.parquet_rows(ref))
            out[f"state:{name}"] = sorted(rows, key=repr)
        for name, ref in sorted(manifest["datasets"].items()):
            if ref["key"].endswith(".parquet"):
                rows = self.parquet_rows(ref)
                if name == "mart_weekly_coverage":  # built_at is the build time
                    rows = [r[:-1] for r in rows]
                out[f"mart:{name}"] = rows
            elif name != "pipeline":
                body = json.loads(read_object(self.store, ref))
                out[f"json:{name}"] = {k: v for k, v in body.items() if k not in VOLATILE}
        for shard, ref in sorted(manifest["repo_shards"]["objects"].items()):
            body = json.loads(read_object(self.store, ref))
            out[f"shard:{shard}"] = {k: v for k, v in body.items() if k not in VOLATILE}
        return out

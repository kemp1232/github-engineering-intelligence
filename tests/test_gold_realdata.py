"""Gold (dbt-duckdb) over the 25 local GH Archive hours of the legacy dataset (read only).

Needs ``GEI_LEGACY_DATA_DIR`` pointing at the legacy ``data/`` directory.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from helpers.gold_env import gold_settings

from github_engineering_intelligence.gold.reader import read_current, read_dataset
from github_engineering_intelligence.gold.runner import run_gold
from github_engineering_intelligence.ingestion.bronze import DirectoryArchiveSource, ingest_hour
from github_engineering_intelligence.metadata.executor import SqliteExecutor
from github_engineering_intelligence.metadata.migrations import apply_migrations
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.silver.builder import run_silver
from github_engineering_intelligence.storage.local import LocalObjectStore

pytestmark = pytest.mark.realdata

LEGACY = os.environ.get("GEI_LEGACY_DATA_DIR")


@pytest.mark.skipif(not LEGACY, reason="set GEI_LEGACY_DATA_DIR to run the real-data Gold build")
def test_gold_build_on_real_archives(tmp_path):
    settings = gold_settings(tmp_path, GEI_DUCKDB_MEMORY_LIMIT="4GB", GEI_DUCKDB_THREADS="2")
    ex = SqliteExecutor(settings.sqlite_path)
    apply_migrations(ex)
    try:
        meta = MetadataStore(ex)
        store = LocalObjectStore(settings.local_root)
        source = DirectoryArchiveSource(Path(LEGACY) / "bronze")
        hours = source.available_hours()
        assert len(hours) == 25
        for hour in hours:
            outcome = ingest_hour(
                hour, store=store, meta=meta, settings=settings, source=source, owner="realdata"
            )
            assert outcome.status == "success", outcome
        run_silver(settings, store, meta, run_id="realdata-silver", log=lambda s: None)
        rows = {d: p.row_count for d, p in meta.get_silver_partitions().items()}
        assert rows == {"2026-11-01": 48932, "2026-11-02": 68817}

        result = run_gold(settings, store, meta, run_id="realdata-gold", log=lambda s: None)
        assert result.status == "published", result
        assert result.dbt["failed"] == 0 and result.dbt["errored"] == 0
        _, manifest = read_current(store)
        assert manifest["checks"]["dbt"]["tests"] >= 200
        overview = json.loads(read_dataset(store, "overview"))
        assert sum(d["total_events"] for d in overview["data"]["daily"]) == sum(rows.values())
        # 25 hours never complete a week: coverage-gated metrics stay null.
        assert overview["coverage"]["complete_weeks"] == 0
        training = json.loads(read_dataset(store, "training"))["data"]
        assert all(c["score"] is None for c in training["repositories"])

        again = run_gold(settings, store, meta, run_id="realdata-gold-2", log=lambda s: None)
        assert again.status == "no_refresh"
    finally:
        ex.close()

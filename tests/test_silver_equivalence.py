"""DuckDB Silver vs legacy PySpark Silver on the 25 local GH Archive hours.

Needs ``GEI_LEGACY_DATA_DIR`` pointing at the legacy ``data/`` directory (read only).
"""

import os
from pathlib import Path

import duckdb
import pytest

from github_engineering_intelligence.ingestion.bronze import DirectoryArchiveSource, ingest_hour
from github_engineering_intelligence.silver.builder import run_silver
from github_engineering_intelligence.silver.equivalence import compare_with_legacy

pytestmark = pytest.mark.realdata

LEGACY = os.environ.get("GEI_LEGACY_DATA_DIR")


@pytest.mark.skipif(not LEGACY, reason="set GEI_LEGACY_DATA_DIR to run the equivalence check")
def test_silver_matches_legacy_pyspark(settings, store, meta, tmp_path):
    legacy = Path(LEGACY)
    source = DirectoryArchiveSource(legacy / "bronze")
    hours = source.available_hours()
    assert len(hours) == 25
    for hour in hours:
        outcome = ingest_hour(
            hour, store=store, meta=meta, settings=settings, source=source, owner="realdata"
        )
        assert outcome.status == "success", outcome

    result = run_silver(settings, store, meta, run_id="realdata", log=lambda s: None)
    assert result.raw == result.valid + result.quarantined
    assert result.quarantined == 1

    current = tmp_path / "current"
    for event_date, partition in meta.get_silver_partitions().items():
        store.get_to_file(partition.object_key, current / f"event_date={event_date}" / "p.parquet")

    con = duckdb.connect()
    try:
        report = compare_with_legacy(con, current, legacy / "silver" / "events")
        quarantine_keys = [t.quarantine_key for t in meta.get_transformations().values()]
        quarantine_files = [str(store.root / k) for k in quarantine_keys if k]
        reasons = con.execute(
            "SELECT rejection_reason, count(*) FROM read_parquet(?) GROUP BY 1", [quarantine_files]
        ).fetchall()
    finally:
        con.close()

    assert report.row_counts_by_date == {
        "2026-11-01": {"new": 48932, "legacy": 48932},
        "2026-11-02": {"new": 68817, "legacy": 68817},
    }
    assert report.missing_ids == 0 and report.extra_ids == 0
    assert report.column_mismatches == dict.fromkeys(report.column_mismatches, 0)
    assert len(report.column_mismatches) == 25  # every legacy column except event_id
    assert report.ok
    assert reasons == [("missing_repo_id", 1)]

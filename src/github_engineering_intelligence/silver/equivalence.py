"""Compare the DuckDB Silver output with the legacy PySpark Silver dataset.

Legacy specifics (plan C3): ``source_file`` is an absolute ``file://`` URI (compared on its
basename), ``event_date`` is a hive partition string (compared as text) and timestamps are
nanosecond parquet values (compared at microsecond precision, UTC).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from github_engineering_intelligence.silver.schema import LEGACY_COLUMNS, SILVER_COLUMNS

_TYPES = dict(SILVER_COLUMNS)


@dataclass(frozen=True)
class EquivalenceReport:
    row_counts_by_date: dict[str, dict[str, int]] = field(default_factory=dict)
    missing_ids: int = 0
    extra_ids: int = 0
    column_mismatches: dict[str, int] = field(default_factory=dict)
    ok: bool = False

    @property
    def new_rows(self) -> int:
        return sum(v["new"] for v in self.row_counts_by_date.values())

    @property
    def legacy_rows(self) -> int:
        return sum(v["legacy"] for v in self.row_counts_by_date.values())


def _glob(path: Path) -> str:
    return "'" + str(Path(path) / "**" / "*.parquet").replace("'", "''") + "'"


def _normalised(column: str, alias: str) -> str:
    ref = f"{alias}.{column}"
    if column == "source_file":
        return f"regexp_extract({ref}, '[^/]+$')"
    if column == "event_date":
        return f"CAST({ref} AS VARCHAR)"
    return f"CAST({ref} AS {_TYPES[column]})"


def compare_with_legacy(
    con: duckdb.DuckDBPyConnection, new_silver_dir: Path, legacy_silver_dir: Path
) -> EquivalenceReport:
    con.execute("SET TimeZone = 'UTC'")
    con.execute(
        f"CREATE OR REPLACE TEMP VIEW eq_new AS SELECT * FROM read_parquet({_glob(new_silver_dir)})"
    )
    con.execute(
        "CREATE OR REPLACE TEMP VIEW eq_legacy AS SELECT * FROM read_parquet("
        f"{_glob(legacy_silver_dir)}, hive_partitioning = true, union_by_name = true)"
    )

    counts: dict[str, dict[str, int]] = {}
    for side in ("new", "legacy"):
        for event_date, rows in con.execute(
            f"SELECT CAST(event_date AS VARCHAR), count(*) FROM eq_{side} GROUP BY 1 ORDER BY 1"
        ).fetchall():
            counts.setdefault(str(event_date), {"new": 0, "legacy": 0})[side] = int(rows)

    missing = con.execute(
        "SELECT count(*) FROM (SELECT event_id FROM eq_legacy EXCEPT SELECT event_id FROM eq_new)"
    ).fetchone()[0]
    extra = con.execute(
        "SELECT count(*) FROM (SELECT event_id FROM eq_new EXCEPT SELECT event_id FROM eq_legacy)"
    ).fetchone()[0]

    mismatch_exprs = ", ".join(
        f"count(*) FILTER (WHERE {_normalised(c, 'n')} IS DISTINCT FROM {_normalised(c, 'l')})"
        for c in LEGACY_COLUMNS
        if c != "event_id"
    )
    row = con.execute(
        f"SELECT {mismatch_exprs} FROM eq_new n JOIN eq_legacy l USING (event_id)"
    ).fetchone()
    names = [c for c in LEGACY_COLUMNS if c != "event_id"]
    mismatches = {name: int(value) for name, value in zip(names, row, strict=True)}

    ok = (
        all(v["new"] == v["legacy"] for v in counts.values())
        and missing == 0
        and extra == 0
        and not any(mismatches.values())
        and bool(counts)
    )
    return EquivalenceReport(counts, int(missing), int(extra), mismatches, ok)

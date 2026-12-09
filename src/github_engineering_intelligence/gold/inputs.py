"""Prepare the ``inputs`` schema of the per-run DuckDB file (plan section 3.6)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from github_engineering_intelligence.gold.params import TechnologyRule
from github_engineering_intelligence.gold.state import load_state
from github_engineering_intelligence.metadata.models import SilverPartitionRecord
from github_engineering_intelligence.silver.schema import COLUMN_NAMES, SILVER_COLUMNS
from github_engineering_intelligence.storage.base import ObjectStore, sha256_path


class InputError(RuntimeError):
    pass


@dataclass(frozen=True)
class InputSummary:
    affected_dates: list[str]
    silver_rows: int
    silver_partitions_read: int
    state_rows: dict[str, int]
    coverage_weeks: int


COVERAGE_COLUMNS: list[tuple[str, str]] = [
    ("week_start", "DATE"),
    ("expected_hours", "INTEGER"),
    ("ingested_hours", "INTEGER"),
    ("transformed_hours", "INTEGER"),
    ("loaded_candidate_hours", "INTEGER"),
    ("verified_loaded_hours", "INTEGER"),
    ("coverage_pct", "DOUBLE"),
    ("coverage_status", "VARCHAR"),
    ("verified_loaded_pct", "DOUBLE"),
    ("verified_coverage_status", "VARCHAR"),
    ("built_at", "TIMESTAMP"),
]


def _paths(paths: Sequence[Path]) -> str:
    return "[" + ", ".join("'" + str(p).replace("'", "''") + "'" for p in paths) + "]"


def prepare_inputs(
    con: duckdb.DuckDBPyConnection,
    store: ObjectStore,
    work: Path,
    *,
    affected_dates: Sequence[str],
    partitions: Mapping[str, SilverPartitionRecord],
    state_refs: Mapping[str, Mapping[str, Mapping[str, Any]]] | None,
    coverage_rows: Sequence[Mapping[str, Any]],
    rules: Sequence[TechnologyRule],
) -> InputSummary:
    con.execute("CREATE SCHEMA inputs")

    body = ", ".join(f"{name} {dtype}" for name, dtype in SILVER_COLUMNS)
    con.execute(f"CREATE TABLE inputs.silver_events ({body})")
    files: list[Path] = []
    for event_date in sorted(affected_dates):
        record = partitions.get(event_date)
        if record is None or not record.object_key:
            continue  # removed or emptied partition: its Gold rows disappear
        if record.object_deleted_at is not None:
            raise InputError(f"silver partition {event_date} was deleted; cannot rebuild it")
        local = Path(work) / "silver" / f"{event_date}.parquet"
        store.get_to_file(record.object_key, local)
        if record.content_hash and sha256_path(local) != record.content_hash:
            raise InputError(f"silver partition {event_date} does not match its content hash")
        files.append(local)
    if files:
        cols = ", ".join(COLUMN_NAMES)
        con.execute(
            f"INSERT INTO inputs.silver_events ({cols}) "
            f"SELECT {cols} FROM read_parquet({_paths(files)})"
        )
    silver_rows = int(con.execute("SELECT count(*) FROM inputs.silver_events").fetchone()[0])
    expected = sum(
        partitions[d].row_count
        for d in affected_dates
        if d in partitions and partitions[d].object_key
    )
    if silver_rows != expected:
        raise InputError(f"loaded {silver_rows} silver rows, metadata says {expected}")

    con.execute("CREATE TABLE inputs.affected_dates (event_date DATE)")
    if affected_dates:
        con.executemany(
            "INSERT INTO inputs.affected_dates VALUES (CAST(? AS DATE))",
            [[d] for d in sorted(set(affected_dates))],
        )

    state_rows = load_state(con, store, work, state_refs)

    body = ", ".join(f"{name} {dtype}" for name, dtype in COVERAGE_COLUMNS)
    con.execute(f"CREATE TABLE inputs.coverage_weeks ({body})")
    if coverage_rows:
        names = [name for name, _ in COVERAGE_COLUMNS]
        placeholders = ", ".join("CAST(? AS TIMESTAMP)" if n == "built_at" else "?" for n in names)
        con.executemany(
            f"INSERT INTO inputs.coverage_weeks VALUES ({placeholders})",
            [
                [(row[n].replace("Z", "") if n == "built_at" and row[n] else row[n]) for n in names]
                for row in coverage_rows
            ],
        )

    con.execute(
        "CREATE TABLE inputs.technology_rules "
        "(category VARCHAR, field VARCHAR, pattern VARCHAR, priority INTEGER)"
    )
    if rules:
        con.executemany(
            "INSERT INTO inputs.technology_rules VALUES (?, ?, ?, ?)",
            [[r.category, r.field, r.pattern, r.priority] for r in rules],
        )
    return InputSummary(
        affected_dates=sorted(set(affected_dates)),
        silver_rows=silver_rows,
        silver_partitions_read=len(files),
        state_rows=state_rows,
        coverage_weeks=len(coverage_rows),
    )

"""DuckDB connection factory with configurable resource limits."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path

import duckdb

from github_engineering_intelligence.config import Settings


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def connect(settings: Settings, *, database: str = ":memory:") -> duckdb.DuckDBPyConnection:
    temp_dir = Path(settings.duckdb_temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(database)
    con.execute(f"SET memory_limit = {_quote(settings.duckdb_memory_limit)}")
    con.execute(f"SET threads = {int(settings.duckdb_threads)}")
    con.execute(f"SET temp_directory = {_quote(str(temp_dir))}")
    con.execute(f"SET max_temp_directory_size = {_quote(settings.duckdb_max_temp_size)}")
    con.execute("SET TimeZone = 'UTC'")
    con.execute("SET preserve_insertion_order = true")
    return con


@contextlib.contextmanager
def single_threaded(con: duckdb.DuckDBPyConnection, threads: int) -> Iterator[None]:
    """Run a block with one thread (byte-deterministic Parquet output), then restore."""
    con.execute("SET threads = 1")
    try:
        yield
    finally:
        con.execute(f"SET threads = {int(threads)}")

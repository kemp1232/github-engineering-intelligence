"""Gold object payloads: canonical JSON and deterministic Parquet files."""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import duckdb

from github_engineering_intelligence.silver.duck import single_threaded
from github_engineering_intelligence.storage.base import sha256_path
from github_engineering_intelligence.storage.keys import gold_object_key

PARQUET_OPTIONS = "FORMAT parquet, COMPRESSION zstd"
JSON_CONTENT_TYPE = "application/json; charset=utf-8"
PARQUET_CONTENT_TYPE = "application/vnd.apache.parquet"


@dataclass(frozen=True)
class ObjectPayload:
    """One content-addressed Gold object written to a local file before upload."""

    dataset: str
    ext: Literal["parquet", "json"]
    path: Path
    sha256: str
    size: int
    row_count: int
    schema: list[dict[str, str]] = field(default_factory=list)

    @property
    def key(self) -> str:
        return gold_object_key(self.dataset, self.sha256, self.ext)

    @property
    def content_type(self) -> str:
        return JSON_CONTENT_TYPE if self.ext == "json" else PARQUET_CONTENT_TYPE

    def ref(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "sha256": self.sha256,
            "size_bytes": self.size,
            "row_count": self.row_count,
            "format": self.ext,
            "schema": list(self.schema),
        }


def normalize(value: Any) -> Any:
    """JSON-safe values: ISO dates, UTC ``Z`` datetimes, floats rounded to 2 decimals."""
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float | Decimal):
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            raise ValueError("NaN / infinity cannot be serialized")
        rounded = round(number, 2)
        return 0.0 if rounded == 0 else rounded
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(dt.UTC).replace(tzinfo=None)
        return value.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): normalize(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [normalize(v) for v in value]
    raise TypeError(f"cannot serialize {type(value).__name__}")


def canonical_json(obj: Any) -> bytes:
    return json.dumps(
        normalize(obj),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    ).encode("utf-8")


def json_payload(dataset: str, obj: Any, work: Path, *, row_count: int) -> ObjectPayload:
    data = canonical_json(obj)
    path = Path(work) / "out" / f"{dataset}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return ObjectPayload(dataset, "json", path, sha256_path(path), len(data), row_count, [])


def describe(con: duckdb.DuckDBPyConnection, select_sql: str) -> list[dict[str, str]]:
    rows = con.execute(f"DESCRIBE {select_sql}").fetchall()
    return [{"name": row[0], "type": row[1]} for row in rows]


def parquet_payload(
    con: duckdb.DuckDBPyConnection,
    dataset: str,
    select_sql: str,
    path: Path,
    *,
    threads: int,
) -> ObjectPayload:
    """COPY a query to ZSTD Parquet single-threaded (byte-deterministic for equal rows)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    target = str(path).replace("'", "''")
    schema = describe(con, select_sql)
    row_count = int(con.execute(f"SELECT count(*) FROM ({select_sql})").fetchone()[0])
    with single_threaded(con, threads):
        con.execute(f"COPY ({select_sql}) TO '{target}' ({PARQUET_OPTIONS})")
    return ObjectPayload(
        dataset, "parquet", path, sha256_path(path), path.stat().st_size, row_count, schema
    )


def rows(con: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> list[dict]:
    cursor = con.execute(sql, params or [])
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

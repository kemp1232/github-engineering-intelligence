"""Typed rows of the metadata tables (fields mirror migrations/d1 columns)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from typing import Any


def _json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, str):
        return json.loads(value)
    return value


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class _Row:
    _json_fields: dict[str, Any] = {}

    @classmethod
    def from_row(cls, row: dict[str, Any]):
        names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        values = {k: v for k, v in row.items() if k in names}
        for name, default in cls._json_fields.items():
            if name in values:
                values[name] = _json(values[name], default)
        return cls(**values)


@dataclass(frozen=True)
class ArchiveRecord(_Row):
    archive_hour: str
    source_url: str
    status: str
    attempt_count: int = 0
    object_key: str | None = None
    content_hash: str | None = None
    size_bytes: int | None = None
    line_count: int | None = None
    error_message: str | None = None
    event_dates: list[str] | None = None
    lease_owner: str | None = None
    ingested_at: str | None = None
    object_deleted_at: str | None = None
    updated_at: str | None = None

    _json_fields = {"event_dates": None}


@dataclass(frozen=True)
class TransformationRecord(_Row):
    archive_hour: str
    content_hash: str
    silver_version: int
    event_dates: list[str]
    raw_count: int
    valid_count: int
    quarantined_count: int
    duplicate_count: int
    quarantine_key: str | None = None
    run_id: str | None = None
    transformed_at: str | None = None

    _json_fields = {"event_dates": []}


@dataclass(frozen=True)
class SilverPartitionRecord(_Row):
    event_date: str
    object_key: str | None
    row_count: int
    content_hash: str | None
    version: int
    schema_version: int
    source_archives: list[str] = field(default_factory=list)
    duplicates_key: str | None = None
    duplicate_row_count: int = 0
    folded_gold_version: str | None = None
    folded_version: int | None = None
    object_deleted_at: str | None = None
    updated_at: str | None = None

    _json_fields = {"source_archives": []}


@dataclass(frozen=True)
class PublicationRecord(_Row):
    version_id: str
    manifest_key: str
    manifest_sha256: str
    status: str
    strategy: str
    created_at: str
    row_counts: dict[str, int]
    model_fingerprint: str
    coverage_fingerprint: str
    previous_version_id: str | None = None
    run_id: str | None = None
    validated_at: str | None = None
    published_at: str | None = None
    error_message: str | None = None

    _json_fields = {"row_counts": {}}


@dataclass(frozen=True)
class RunRecord(_Row):
    run_id: str
    trigger: str
    status: str
    started_at: str
    finished_at: str | None = None
    git_sha: str | None = None
    stats: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    _json_fields = {"stats": {}}


@dataclass(frozen=True)
class QualityResult(_Row):
    scope: str
    subject: str
    check_name: str
    status: str
    observed: float | None = None
    expected: float | None = None
    details: dict[str, Any] | None = None

    _json_fields = {"details": None}


@dataclass(frozen=True)
class StorageUsageRow(_Row):
    prefix: str
    object_count: int
    total_bytes: int


@dataclass(frozen=True)
class CoverageWeekRow(_Row):
    week_start: str
    ingested_hours: int
    transformed_hours: int
    verified_hours: int
    verified_pct: float
    status: str
    expected_hours: int = 168
    gold_version_id: str | None = None

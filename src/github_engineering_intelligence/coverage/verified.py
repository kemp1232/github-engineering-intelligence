"""Verified coverage: hours whose Silver partitions were consumed by a Gold build.

Ported from coverage/verified.py and coverage/fingerprint.py (70c251c). The legacy check
compared the ClickHouse loading manifest with the Silver files; here a partition is
verified when its current version equals the version recorded in the Gold manifest
(``consumed_versions``). ``get_published_coverage_fingerprint`` (ClickHouse) is dropped;
the published fingerprint lives in the Gold manifest.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime

from github_engineering_intelligence.coverage.weekly import hour_sets
from github_engineering_intelligence.metadata.models import (
    ArchiveRecord,
    SilverPartitionRecord,
    TransformationRecord,
)

FINGERPRINT_EXCLUDED = frozenset({"built_at"})


def verified_hours(
    archives: Iterable[ArchiveRecord],
    transformations: Iterable[TransformationRecord],
    partitions: Mapping[str, SilverPartitionRecord],
    consumed_versions: Mapping[str, int] | None,
) -> set[datetime]:
    return hour_sets(archives, transformations, partitions, consumed_versions).verified


def candidate_hours(
    archives: Iterable[ArchiveRecord],
    transformations: Iterable[TransformationRecord],
    partitions: Mapping[str, SilverPartitionRecord],
) -> set[datetime]:
    return hour_sets(archives, transformations, partitions, None).candidate


def coverage_fingerprint(rows: Sequence[Mapping]) -> str:
    """Order-independent sha256 of weekly coverage rows, ignoring ``built_at``."""
    if not rows:
        raise ValueError("coverage snapshot is empty")
    records = []
    for row in rows:
        record = {k: v for k, v in row.items() if k not in FINGERPRINT_EXCLUDED}
        week = record["week_start"]
        record["week_start"] = week if isinstance(week, str) else week.isoformat()
        records.append(record)
    records.sort(key=lambda r: r["week_start"])
    if len({r["week_start"] for r in records}) != len(records):
        raise ValueError("duplicate coverage weeks detected")
    payload = json.dumps(records, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

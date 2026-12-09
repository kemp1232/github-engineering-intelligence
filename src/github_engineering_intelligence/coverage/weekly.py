"""Weekly archive coverage (168 expected hours per Monday-start UTC week).

Ported from the legacy SQLite-manifest version (coverage/weekly.py at 70c251c) onto the
metadata store records. The legacy column names are kept (plan C12):

- ``ingested_hours``: archives with status ``success``.
- ``transformed_hours``: archives whose transformation matches the recorded content hash
  and the current Silver schema version.
- ``loaded_candidate_hours``: ingested and transformed hours whose event dates are all
  backed by a current Silver partition (object present, or already folded into Gold).
- ``verified_loaded_hours``: candidate hours whose partitions are exactly the versions
  consumed by the Gold build (``consumed_versions``); 0 when no build is given.

Weeks between the first and last observed week are emitted as ``missing`` (never skipped),
so a gap is never mistaken for zero activity.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from github_engineering_intelligence.metadata.models import (
    ArchiveRecord,
    SilverPartitionRecord,
    TransformationRecord,
)
from github_engineering_intelligence.silver.schema import SILVER_SCHEMA_VERSION
from github_engineering_intelligence.timeutil import parse_iso_z

EXPECTED_WEEKLY_HOURS = 168


def get_week_start(value: date) -> date:
    if isinstance(value, datetime):
        value = value.date()
    return value - timedelta(days=value.weekday())


def parse_archive_hour(value: str) -> datetime:
    """Naive UTC hour from a GH Archive filename (``2026-11-02-9.json.gz``) or ISO text."""
    text = value.strip()
    if text.endswith(".json.gz"):
        stem = text.removesuffix(".json.gz")
        archive_date, hour = stem.rsplit("-", 1)
        return datetime.fromisoformat(f"{archive_date}T{int(hour):02d}:00:00")
    parsed = parse_iso_z(text)
    if parsed.minute or parsed.second or parsed.microsecond:
        raise ValueError(f"archive hour {value!r} is not a full hour")
    return parsed


def _status(hours: int) -> str:
    if hours == 0:
        return "missing"
    if hours == EXPECTED_WEEKLY_HOURS:
        return "complete"
    return "partial"


def _pct(hours: int) -> float:
    return round(hours * 100 / EXPECTED_WEEKLY_HOURS, 2)


@dataclass(frozen=True)
class HourSets:
    ingested: set[datetime]
    transformed: set[datetime]
    candidate: set[datetime]
    verified: set[datetime]


def partition_is_current(partition: SilverPartitionRecord | None) -> bool:
    """A partition backs Gold when its object exists or it was folded at this version."""
    if partition is None or partition.schema_version != SILVER_SCHEMA_VERSION:
        return False
    if partition.object_deleted_at is None:
        return True
    return partition.folded_version is not None and partition.folded_version >= partition.version


def hour_sets(
    archives: Iterable[ArchiveRecord],
    transformations: Iterable[TransformationRecord],
    partitions: Mapping[str, SilverPartitionRecord],
    consumed_versions: Mapping[str, int] | None = None,
) -> HourSets:
    by_hour = {a.archive_hour: a for a in archives}
    ingested = {parse_archive_hour(h) for h, a in by_hour.items() if a.status == "success"}
    transformed: set[datetime] = set()
    candidate: set[datetime] = set()
    verified: set[datetime] = set()
    for t in transformations:
        archive = by_hour.get(t.archive_hour)
        if (
            archive is None
            or t.silver_version != SILVER_SCHEMA_VERSION
            or t.content_hash != archive.content_hash
        ):
            continue
        hour = parse_archive_hour(t.archive_hour)
        transformed.add(hour)
        if archive.status != "success" or not t.event_dates:
            continue
        if not all(partition_is_current(partitions.get(d)) for d in t.event_dates):
            continue
        candidate.add(hour)
        if consumed_versions is not None and all(
            consumed_versions.get(d) == partitions[d].version for d in t.event_dates
        ):
            verified.add(hour)
    return HourSets(ingested, transformed, candidate, verified)


def calculate_weekly_coverage(
    archives: Iterable[ArchiveRecord],
    transformations: Iterable[TransformationRecord],
    partitions: Mapping[str, SilverPartitionRecord],
    consumed_versions: Mapping[str, int] | None = None,
    built_at: str | None = None,
) -> list[dict]:
    sets = hour_sets(archives, transformations, partitions, consumed_versions)
    weekly: dict[date, dict[str, int]] = defaultdict(
        lambda: {
            "ingested_hours": 0,
            "transformed_hours": 0,
            "loaded_candidate_hours": 0,
            "verified_loaded_hours": 0,
        }
    )
    for name, hours in (
        ("ingested_hours", sets.ingested),
        ("transformed_hours", sets.transformed),
        ("loaded_candidate_hours", sets.candidate),
        ("verified_loaded_hours", sets.verified),
    ):
        for hour in hours:
            weekly[get_week_start(hour.date())][name] += 1
    if not weekly:
        return []

    results = []
    week = min(weekly)
    last = max(weekly)
    while week <= last:
        metrics = dict(weekly[week]) if week in weekly else dict(weekly.default_factory())
        candidate = metrics["loaded_candidate_hours"]
        verified = metrics["verified_loaded_hours"]
        results.append(
            {
                "week_start": week.isoformat(),
                "expected_hours": EXPECTED_WEEKLY_HOURS,
                **metrics,
                "coverage_pct": _pct(candidate),
                "coverage_status": _status(candidate),
                "verified_loaded_pct": _pct(verified),
                "verified_coverage_status": _status(verified),
                "built_at": built_at,
            }
        )
        week += timedelta(weeks=1)
    return results

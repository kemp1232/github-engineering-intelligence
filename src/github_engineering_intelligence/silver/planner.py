"""Silver change detection and partition planning."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from github_engineering_intelligence.metadata.models import ArchiveRecord, TransformationRecord


@dataclass(frozen=True)
class ArchiveChanges:
    new: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.new or self.modified or self.removed)

    def as_dict(self) -> dict[str, list[str]]:
        return {
            "new": list(self.new),
            "modified": list(self.modified),
            "removed": list(self.removed),
            "unchanged": list(self.unchanged),
        }


def detect_changes(
    archives: Mapping[str, ArchiveRecord],
    transformations: Mapping[str, TransformationRecord],
    schema_version: int,
) -> ArchiveChanges:
    """Compare ingested archives with what Silver has transformed.

    - new: ``success`` archive never transformed.
    - modified: transformed with a different content hash or Silver schema version.
    - removed: transformed, but the archive is now ``missing`` (404 on re-ingest or removed
      by an operator). A deleted bronze object (retention) is not a removal.
    - blocked: transformed, but currently ``processing``/``failed``; its rows are kept.
    """
    new, modified, removed, unchanged, blocked = [], [], [], [], []
    for hour in sorted(archives):
        record = archives[hour]
        if record.status != "success":
            continue
        previous = transformations.get(hour)
        if previous is None:
            new.append(hour)
        elif previous.content_hash != record.content_hash or (
            previous.silver_version != schema_version
        ):
            modified.append(hour)
        else:
            unchanged.append(hour)
    for hour in sorted(transformations):
        record = archives.get(hour)
        if record is None or record.status == "missing":
            removed.append(hour)
        elif record.status != "success":
            blocked.append(hour)
    return ArchiveChanges(new, modified, removed, unchanged, blocked)


def plan_partitions(
    changes: dict,
    processed_archives: dict,
    current_event_dates: dict,
) -> dict:
    """Verbatim port of transformations/partition_planner.py (70c251c)."""
    affected_dates = set()

    # Include previous dates for modified or removed files.
    for name in changes["modified"] + changes["removed"]:
        affected_dates.update(processed_archives[name]["event_dates"])

    # Include actual event dates from new or modified files.
    for name in changes["new"] + changes["modified"]:
        affected_dates.update(current_event_dates[name])

    # Combine existing and newly discovered archive mappings.
    archive_dates = {
        name: metadata["event_dates"]
        for name, metadata in processed_archives.items()
        if name not in changes["removed"]
    }

    archive_dates.update(current_event_dates)

    # Select every archive contributing to affected dates.
    archives_to_process = sorted(
        name for name, dates in archive_dates.items() if affected_dates.intersection(dates)
    )

    return {
        "affected_dates": sorted(affected_dates),
        "archives_to_process": archives_to_process,
    }

"""Historical backfill over an end-exclusive range of full UTC hours."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from github_engineering_intelligence.ingestion.bronze import IngestOutcome
from github_engineering_intelligence.timeutil import hours_between, require_full_hour


@dataclass(frozen=True)
class BackfillSummary:
    total: int
    successful: int
    skipped: int
    missing: int
    failed: int
    ok: bool


def hour_range(start: datetime, end: datetime) -> list[datetime]:
    start = require_full_hour(start)
    end = require_full_hour(end)
    if start >= end:
        raise ValueError("Start must be earlier than end")
    return hours_between(start, end)


def backfill_archives(
    start: datetime,
    end: datetime,
    *,
    max_archives: int,
    ingest: Callable[[datetime], IngestOutcome],
    log: Callable[[str], None] = print,
) -> BackfillSummary:
    hours = hour_range(start, end)
    if max_archives < 1:
        raise ValueError("max_archives must be >= 1")
    if len(hours) > max_archives:
        raise ValueError(
            f"range covers {len(hours)} hours, above max_archives={max_archives}; "
            "narrow the range or raise the limit"
        )
    counts = {"successful": 0, "skipped": 0, "missing": 0, "failed": 0}
    for hour in hours:
        outcome = ingest(hour)
        if outcome.status in ("success", "unchanged"):
            counts["successful"] += 1
        elif outcome.status in ("skipped", "dry_run", "busy"):
            counts["skipped"] += 1
        elif outcome.status == "missing":
            counts["missing"] += 1
        else:
            counts["failed"] += 1
        log(f"{outcome.hour} {outcome.status}" + (f": {outcome.error}" if outcome.error else ""))

    summary = BackfillSummary(
        total=len(hours),
        ok=counts["missing"] == 0 and counts["failed"] == 0,
        **counts,
    )
    log("Backfill summary")
    log("----------------")
    log(f"Total:      {summary.total}")
    log(f"Successful: {summary.successful}")
    log(f"Skipped:    {summary.skipped}")
    log(f"Missing:    {summary.missing}")
    log(f"Failed:     {summary.failed}")
    return summary

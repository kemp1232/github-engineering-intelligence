"""End-to-end pipeline run: ingest -> Silver -> Gold under the pipeline lock.

Exit codes: 0 succeeded or no_op, 1 failure, 2 skipped (lock held), 3 stopped by budget.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.gold.runner import run_gold
from github_engineering_intelligence.ingestion.backfill import hour_range
from github_engineering_intelligence.ingestion.bronze import (
    ArchiveSource,
    DirectoryArchiveSource,
    HttpArchiveSource,
    ingest_hour,
)
from github_engineering_intelligence.ingestion.schedule import select_scheduled_hours
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.ops.budgets import (
    BudgetExceededError,
    Deadline,
    UploadBudget,
    estimate_operations,
    load_budgets,
)
from github_engineering_intelligence.ops.lock import LockNotAcquired, default_owner, pipeline_lock
from github_engineering_intelligence.silver.builder import run_silver
from github_engineering_intelligence.storage.base import ObjectStore
from github_engineering_intelligence.timeutil import utcnow

Mode = Literal["scheduled", "backfill", "repair"]
EXIT_OK, EXIT_FAILURE, EXIT_LOCKED, EXIT_BUDGET = 0, 1, 2, 3
TRIGGERS = {"scheduled": "schedule", "backfill": "backfill", "repair": "repair"}


@dataclass
class RunSummary:
    run_id: str
    mode: str
    status: str
    exit_code: int
    stats: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


def _select_hours(
    mode: Mode,
    meta: MetadataStore,
    source: ArchiveSource,
    now: datetime,
    start: datetime | None,
    end: datetime | None,
    limit: int,
) -> list[datetime]:
    if mode == "repair":
        return []
    if mode == "scheduled":
        return select_scheduled_hours(meta, now, initial_start=start, max_archives=limit)
    if isinstance(source, DirectoryArchiveSource):
        # Only hours whose file exists: an absent file is a gap in the local copy, not an
        # upstream 404, and recording it as ``missing`` would stop scheduled runs retrying it.
        hours = [
            h
            for h in source.available_hours()
            if (start is None or h >= start) and (end is None or h < end)
        ]
    else:
        if start is None or end is None:
            raise ValueError("backfill needs --start and --end")
        hours = hour_range(start, end)
    if len(hours) > limit:
        raise ValueError(
            f"range covers {len(hours)} hours, above max_archives={limit}; narrow the range"
        )
    return hours


def run_pipeline(
    settings: Settings,
    *,
    store: ObjectStore,
    meta: MetadataStore,
    mode: Mode,
    source: ArchiveSource | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    max_archives: int | None = None,
    dry_run: bool = False,
    budget_minutes: float | None = None,
    repair_dates: Sequence[str] = (),
    force_gold_full: bool = False,
    clock: Callable[[], datetime] | None = None,
    log: Callable[[str], None] = print,
    owner: str | None = None,
    git_sha: str | None = None,
    min_valid_line_ratio: float | None = None,
) -> RunSummary:
    if mode not in TRIGGERS:
        raise ValueError(f"unknown mode {mode!r}")
    clock = clock or (lambda: settings.fixed_now or utcnow())
    budgets = load_budgets(settings.budgets_path)
    cap = budgets.max_archives_scheduled if mode == "scheduled" else budgets.max_archives_backfill
    limit = min(max_archives or cap, cap)
    if limit < 1:
        raise ValueError("max_archives must be >= 1")
    source = source or HttpArchiveSource()
    owner = owner or default_owner()
    run_id = f"{mode}-{clock():%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    ttl = timedelta(minutes=budgets.lock_ttl_minutes)
    stats: dict[str, Any] = {"mode": mode}
    try:
        lock = pipeline_lock(meta, owner, ttl)
        handle = lock.__enter__()
    except LockNotAcquired as error:
        meta.start_run(run_id, TRIGGERS[mode], git_sha)
        meta.finish_run(run_id, "skipped_locked", stats, str(error))
        log(f"skipped: {error}")
        return RunSummary(run_id, mode, "skipped_locked", EXIT_LOCKED, stats, str(error))
    try:
        meta.start_run(run_id, TRIGGERS[mode], git_sha)
        try:
            summary = _locked_body(
                settings,
                store,
                meta,
                budgets,
                mode,
                source,
                start,
                end,
                limit,
                dry_run,
                budget_minutes,
                repair_dates,
                force_gold_full,
                clock,
                log,
                owner,
                run_id,
                handle.renew,
                stats,
                min_valid_line_ratio,
            )
        except BudgetExceededError as error:
            meta.finish_run(run_id, "stopped_budget", stats, str(error))
            log(f"stopped by budget: {error}")
            return RunSummary(run_id, mode, "stopped_budget", EXIT_BUDGET, stats, str(error))
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            meta.finish_run(run_id, "failed", stats, message[:4000])
            log(f"failed: {message}")
            return RunSummary(run_id, mode, "failed", EXIT_FAILURE, stats, message)
        meta.finish_run(run_id, summary.status, stats, summary.error)
        return summary
    finally:
        lock.__exit__(None, None, None)


def _locked_body(
    settings,
    store,
    meta,
    budgets,
    mode,
    source,
    start,
    end,
    limit,
    dry_run,
    budget_minutes,
    repair_dates,
    force_gold_full,
    clock,
    log,
    owner,
    run_id,
    renew,
    stats,
    min_valid_line_ratio,
) -> RunSummary:
    recovered = meta.recover_stale_processing(timedelta(minutes=budgets.stale_processing_minutes))
    if recovered:
        stats["recovered_stale"] = recovered
    deadline = Deadline.for_run(budgets, clock, budget_minutes)
    budget = UploadBudget.from_store(budgets, store)
    hours = _select_hours(mode, meta, source, clock(), start, end, limit)
    counts: dict[str, int] = {}
    stopped_at = None
    for hour in hours:
        if not deadline.ingest_allowed():
            stopped_at = hour.isoformat()
            break
        outcome = ingest_hour(
            hour,
            store=store,
            meta=meta,
            settings=settings,
            source=source,
            owner=owner,
            dry_run=dry_run,
            budget=budget,
            min_valid_line_ratio=min_valid_line_ratio or budgets.min_valid_line_ratio,
        )
        counts[outcome.status] = counts.get(outcome.status, 0) + 1
        log(f"{outcome.hour} {outcome.status}" + (f": {outcome.error}" if outcome.error else ""))
        renew()
    stats["ingest"] = counts
    stats["ingest_planned"] = len(hours)
    if stopped_at:
        stats["deadline_stopped_ingest_at"] = stopped_at
    if dry_run:
        stats["estimate"] = estimate_operations(len(hours), 0, 0).as_dict()
        return RunSummary(run_id, mode, "no_op", EXIT_OK, stats)

    silver = run_silver(
        settings,
        store,
        meta,
        run_id=run_id,
        repair_dates=list(repair_dates),
        budget=budget,
        log=log,
    )
    stats["silver"] = asdict(silver)
    renew()
    gold = run_gold(
        settings,
        store,
        meta,
        run_id=run_id,
        force_full=force_gold_full,
        budget=budget,
        clock=clock,
        log=log,
    )
    stats["gold"] = {
        "status": gold.status,
        "strategy": gold.strategy,
        "version_id": gold.version_id,
        "affected_dates": len(gold.affected_dates),
        "dbt": gold.dbt,
        "timings": gold.timings,
        "uploaded_objects": gold.uploaded_objects,
    }
    stats["estimate"] = estimate_operations(
        sum(counts.values()), silver.partitions_written, gold.uploaded_objects
    ).as_dict()
    if budget.warnings:
        stats["budget_warnings"] = budget.warnings
    if gold.status == "cas_lost":
        return RunSummary(run_id, mode, "failed", EXIT_FAILURE, stats, "gold pointer CAS lost")
    failed = counts.get("failed", 0)
    if failed:
        return RunSummary(
            run_id, mode, "failed", EXIT_FAILURE, stats, f"{failed} archives failed to ingest"
        )
    changed = counts.get("success", 0) or silver.partitions_written or silver.affected_dates
    if not changed and gold.status in ("no_refresh", "noop"):
        return RunSummary(run_id, mode, "no_op", EXIT_OK, stats)
    return RunSummary(run_id, mode, "succeeded", EXIT_OK, stats)

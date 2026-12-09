"""Gold run: plan -> inputs -> dbt build -> export -> validate -> publish (plan section 4)."""

from __future__ import annotations

import hashlib
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.coverage.verified import coverage_fingerprint
from github_engineering_intelligence.coverage.weekly import calculate_weekly_coverage
from github_engineering_intelligence.gold.dbt_runner import DbtResult, run_dbt_build
from github_engineering_intelligence.gold.exporter import (
    ExportContext,
    coverage_summary,
    data_range,
    export_dashboards,
    export_marts,
    export_repositories,
)
from github_engineering_intelligence.gold.fingerprint import (
    STATE_SCHEMA_VERSION,
    model_fingerprint,
)
from github_engineering_intelligence.gold.inputs import prepare_inputs
from github_engineering_intelligence.gold.params import load_analytics, load_technology_rules
from github_engineering_intelligence.gold.planner import GoldSourceState, RefreshPlan, plan_refresh
from github_engineering_intelligence.gold.publisher import (
    MANIFEST_VERSION,
    SnapshotValidationError,
    publish,
    reconcile_publications,
)
from github_engineering_intelligence.gold.reader import read_current
from github_engineering_intelligence.gold.serialize import canonical_json
from github_engineering_intelligence.gold.state import (
    STATE_SPECS,
    check_state_schemas,
    export_state,
)
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.ops.budgets import (
    Budgets,
    UploadBudget,
    check_upload,
    load_budgets,
    measure_storage,
)
from github_engineering_intelligence.silver.duck import connect
from github_engineering_intelligence.silver.schema import SILVER_SCHEMA_VERSION
from github_engineering_intelligence.storage.base import ObjectStore
from github_engineering_intelligence.storage.keys import new_version_id
from github_engineering_intelligence.timeutil import iso_z, utcnow

GoldStatus = Literal["published", "noop", "no_refresh", "cas_lost", "dry_run"]


class GoldError(RuntimeError):
    pass


class DbtBuildFailedError(GoldError):
    pass


class StateUpgradeRequiresBackfillError(GoldError):
    """state_upgrade_requires_backfill: dates without Silver cannot be rebuilt (plan C13)."""


@dataclass
class GoldResult:
    status: GoldStatus
    strategy: str
    reason: str
    version_id: str | None = None
    affected_dates: list[str] = field(default_factory=list)
    dbt: dict[str, int] | None = None
    timings: dict[str, float] = field(default_factory=dict)
    uploaded_objects: int = 0
    uploaded_bytes: int = 0
    payload_bytes: dict[str, int] = field(default_factory=dict)
    row_counts: dict[str, int] = field(default_factory=dict)
    reconcile_actions: list[str] = field(default_factory=list)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _mixed(dates: list[str]) -> dict[str, Any]:
    return {
        "count": len(dates),
        "start": dates[0] if dates else None,
        "end": dates[-1] if dates else None,
    }


def pipeline_info(
    store: ObjectStore,
    meta: MetadataStore,
    budgets: Budgets,
    *,
    version_id: str,
    created_at: str,
    strategy: str,
    model_fp: str,
    affected_dates: list[str],
    dbt: DbtResult,
) -> dict[str, Any]:
    """PipelineData of the snapshot (live runs come from D1 via the Worker)."""
    usage = measure_storage(store)
    used = usage["total"][1]
    transformations = meta.get_transformations()
    partitions = meta.get_silver_partitions()
    by_reason: dict[str, int] = {}
    details = meta.latest_quality_details("quarantined_rows")
    for hour in transformations:
        for reason, count in (details.get(hour, {}).get("by_reason") or {}).items():
            by_reason[reason] = by_reason.get(reason, 0) + int(count)
    archives = {"success": 0, "missing": 0, "failed": 0, "processing": 0}
    for record in meta.list_archives():
        archives[record.status] = archives.get(record.status, 0) + 1
    return {
        "snapshot": {
            "version_id": version_id,
            "created_at": created_at,
            "strategy": strategy,
            "model_fingerprint": model_fp,
            "affected_dates": affected_dates,
        },
        "layers": {
            name.rstrip("/"): {"objects": usage[name][0], "bytes": usage[name][1]}
            for name in ("bronze/", "silver/", "gold/")
        },
        "quality": {
            "raw": sum(t.raw_count for t in transformations.values()),
            "valid": sum(t.valid_count for t in transformations.values()),
            "quarantined": sum(t.quarantined_count for t in transformations.values()),
            "duplicates": sum(p.duplicate_row_count for p in partitions.values()),
            "by_reason": dict(sorted(by_reason.items())),
        },
        "budgets": {
            "r2_bytes_used": used,
            "r2_warn_bytes": budgets.r2_warn_bytes,
            "r2_hard_bytes": budgets.r2_hard_bytes,
            "level": check_upload(used, 0, budgets).level,
        },
        "dbt": {"passed": dbt.passed, "failed": dbt.failed, "warned": dbt.warned},
        "archives": archives,
    }


def run_gold(
    settings: Settings,
    store: ObjectStore,
    meta: MetadataStore,
    *,
    run_id: str,
    force_full: bool = False,
    dry_run: bool = False,
    budget: UploadBudget | None = None,
    clock: Callable[[], datetime] | None = None,
    log: Callable[[str], None] = print,
    keep_work: bool = False,
) -> GoldResult:
    timings: dict[str, float] = {}
    started = time.perf_counter()
    clock = clock or (lambda: settings.fixed_now or utcnow())
    now = clock()
    created_at = iso_z(now)
    budgets = load_budgets(settings.budgets_path)
    params = load_analytics(settings.analytics_path, budgets.raw)
    rules_version, rules = load_technology_rules(settings.technology_rules_path)

    actions = [] if dry_run else reconcile_publications(store, meta)
    for action in actions:
        log(f"reconcile: {action}")
    pointer, manifest = read_current(store)

    archives = meta.list_archives()
    transformations = meta.get_transformations()
    partitions = meta.get_silver_partitions()
    current_parts = {
        d: {"version": p.version, "row_count": p.row_count, "content_hash": p.content_hash}
        for d, p in sorted(partitions.items())
    }
    if not current_parts and manifest is None:
        return GoldResult("no_refresh", "no_refresh", "no Silver partitions yet")
    consumed = {d: p.version for d, p in partitions.items()}
    coverage_rows = calculate_weekly_coverage(
        archives, transformations.values(), partitions, consumed, built_at=created_at
    )
    coverage_fp = coverage_fingerprint(coverage_rows) if coverage_rows else _sha(b"[]")
    model_fp = model_fingerprint(
        config_files={
            "config/analytics.yml": settings.analytics_path,
            "config/technology_rules.yml": settings.technology_rules_path,
        }
    )
    current = GoldSourceState(STATE_SCHEMA_VERSION, model_fp, coverage_fp, current_parts)
    previous = GoldSourceState.from_manifest(manifest) if manifest else None
    plan: RefreshPlan = plan_refresh(current, previous)
    if force_full and plan.strategy != "full_rebuild":
        removed = set(previous.partitions) - set(current_parts) if previous else set()
        plan = replace(
            plan,
            strategy="full_rebuild",
            reason="forced full rebuild",
            affected_dates=sorted(set(current_parts) | removed),
        )
    log(f"gold plan: {plan.strategy} ({plan.reason}); affected dates: {plan.affected_dates}")
    if plan.strategy == "no_refresh":
        return GoldResult("no_refresh", plan.strategy, plan.reason, reconcile_actions=actions)
    if dry_run:
        return GoldResult("dry_run", plan.strategy, plan.reason, affected_dates=plan.affected_dates)

    full = plan.strategy == "full_rebuild"
    schema_changed = previous is not None and previous.state_schema_version != STATE_SCHEMA_VERSION
    unavailable = sorted(
        d
        for d in plan.affected_dates
        if d in partitions
        and partitions[d].object_key
        and partitions[d].object_deleted_at is not None
    )
    if unavailable and (not full or manifest is None or schema_changed):
        raise StateUpgradeRequiresBackfillError(
            f"state_upgrade_requires_backfill: Silver objects of {unavailable} were deleted by "
            "retention; re-ingest and repair those dates first"
        )
    affected = [d for d in plan.affected_dates if d not in set(unavailable)]
    if full and previous is not None and previous.model_fingerprint != model_fp:
        mixed = _mixed(unavailable)
    elif manifest is not None:
        mixed = dict(manifest["source"].get("state_mixed_fingerprint_dates") or _mixed([]))
    else:
        mixed = _mixed([])
    state_refs = manifest["state"] if manifest is not None and not schema_changed else None

    work = Path(settings.work_dir) / f"gold-{run_id}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    db_path = work / "gold.duckdb"
    try:
        t0 = time.perf_counter()
        con = connect(settings, database=str(db_path))
        try:
            summary = prepare_inputs(
                con,
                store,
                work,
                affected_dates=affected,
                partitions=partitions,
                state_refs=state_refs,
                coverage_rows=coverage_rows,
                rules=rules,
            )
        finally:
            con.close()
        timings["inputs_s"] = round(time.perf_counter() - t0, 3)
        log(
            f"inputs: {summary.silver_rows} silver rows from {summary.silver_partitions_read} "
            f"partitions; state rows {summary.state_rows}"
        )

        t0 = time.perf_counter()
        dbt = run_dbt_build(db_path, work / "dbt", params.dbt_vars(), settings=settings)
        timings["dbt_s"] = round(time.perf_counter() - t0, 3)
        log(f"dbt: {dbt.summary()} ({dbt.tests} tests)")
        if not dbt.ok:
            failing = [r for r in dbt.results if r["status"] not in ("success", "pass")]
            raise DbtBuildFailedError(
                f"dbt build failed ({dbt.summary()}): {failing[:5]}\n{dbt.log_tail[-2000:]}"
            )

        t0 = time.perf_counter()
        con = connect(settings, database=str(db_path))
        try:
            check_state_schemas(con)
            new_state, state_payloads = export_state(
                con,
                work,
                full=full,
                affected_dates=affected,
                previous_refs=state_refs,
                threads=settings.duckdb_threads,
                log=log,
            )
            for name, spec in STATE_SPECS.items():
                total = con.execute(f"SELECT count(*) FROM main.{spec.model}").fetchone()[0]
                in_refs = sum(int(r["row_count"]) for r in new_state[name].values())
                if total != in_refs:
                    raise SnapshotValidationError(
                        [f"state {name}: refs hold {in_refs} rows, model has {total}"]
                    )
            marts = export_marts(con, work, threads=settings.duckdb_threads)
            content_digest = _sha(
                canonical_json(
                    {
                        "model_fingerprint": model_fp,
                        "coverage_fingerprint": coverage_fp,
                        "state_schema_version": STATE_SCHEMA_VERSION,
                        "silver_partitions": current_parts,
                        "state": {
                            n: {m: r["sha256"] for m, r in months.items()}
                            for n, months in new_state.items()
                        },
                        # mart_weekly_coverage carries built_at; its content is already in
                        # the coverage fingerprint.
                        "marts": {
                            n: p.sha256 for n, p in marts.items() if n != "mart_weekly_coverage"
                        },
                    }
                )
            )
            if manifest is not None and manifest.get("content_digest") == content_digest:
                log("gold: computed snapshot equals the current one; nothing to publish")
                return GoldResult(
                    "noop",
                    plan.strategy,
                    "identical content",
                    version_id=manifest["version_id"],
                    affected_dates=affected,
                    dbt=dbt.summary(),
                    timings=timings,
                    reconcile_actions=actions,
                )
            version_id = new_version_id(now, _sha(f"{content_digest}:{run_id}".encode()))
            ctx = ExportContext(
                version_id=version_id,
                generated_at=created_at,
                work=work,
                threads=settings.duckdb_threads,
                params=params,
                rules_version=rules_version,
                coverage_rows=coverage_rows,
                pipeline=pipeline_info(
                    store,
                    meta,
                    budgets,
                    version_id=version_id,
                    created_at=created_at,
                    strategy=plan.strategy,
                    model_fp=model_fp,
                    affected_dates=affected,
                    dbt=dbt,
                ),
            )
            dashboards = export_dashboards(con, ctx)
            index_payload, shard_payloads = export_repositories(con, ctx)
            expected_counts = {
                name: int(con.execute(f"SELECT count(*) FROM main.{name}").fetchone()[0])
                for name in marts
            }
            snapshot_range = data_range(con)
        finally:
            con.close()
        timings["export_s"] = round(time.perf_counter() - t0, 3)

        datasets = {name: p.ref() for name, p in marts.items()}
        datasets.update({name: p.ref() for name, p in dashboards.items()})
        datasets["repositories"] = index_payload.ref()
        json_sizes = [
            p.size for p in (*dashboards.values(), index_payload, *shard_payloads.values())
        ]
        manifest_body = {
            "manifest_version": MANIFEST_VERSION,
            "version_id": version_id,
            "previous_version_id": pointer.version_id if pointer else None,
            "created_at": created_at,
            "run_id": run_id,
            "strategy": plan.strategy,
            "model_fingerprint": model_fp,
            "coverage_fingerprint": coverage_fp,
            "content_digest": content_digest,
            "state_schema_version": STATE_SCHEMA_VERSION,
            "silver_schema_version": SILVER_SCHEMA_VERSION,
            "source": {
                "silver_partitions": current_parts,
                "affected_dates": affected,
                "state_mixed_fingerprint_dates": mixed,
            },
            "data_range": snapshot_range,
            "state": new_state,
            "datasets": dict(sorted(datasets.items())),
            "repo_shards": {
                "count": params.dashboard["repo_shards"],
                "objects": {str(s): p.ref() for s, p in sorted(shard_payloads.items())},
            },
            "checks": {
                "dbt": {**dbt.summary(), "tests": dbt.tests},
                "row_counts_verified": True,
                "objects_verified": True,
                "payload_bytes_max": max(json_sizes) if json_sizes else 0,
            },
            "coverage": coverage_summary(coverage_rows),
        }
        payloads = [
            *state_payloads,
            *marts.values(),
            *dashboards.values(),
            index_payload,
            *shard_payloads.values(),
        ]
        t0 = time.perf_counter()
        outcome = publish(
            store,
            meta,
            manifest_body,
            payloads,
            previous_pointer=pointer,
            dbt=dbt,
            budget=budget,
            expected_counts=expected_counts,
            max_payload_bytes=params.dashboard["max_payload_bytes"],
            clock=clock,
            log=log,
        )
        timings["publish_s"] = round(time.perf_counter() - t0, 3)
        timings["total_s"] = round(time.perf_counter() - started, 3)
        log(f"gold: {outcome.status} {outcome.version_id}")
        return GoldResult(
            outcome.status,
            plan.strategy,
            plan.reason,
            version_id=outcome.version_id,
            affected_dates=affected,
            dbt=dbt.summary(),
            timings=timings,
            uploaded_objects=outcome.uploaded_objects,
            uploaded_bytes=outcome.uploaded_bytes,
            payload_bytes={
                **{n: p.size for n, p in dashboards.items()},
                "repositories": index_payload.size,
                "repo_shards_total": sum(p.size for p in shard_payloads.values()),
            },
            row_counts={n: int(r["row_count"]) for n, r in datasets.items()},
            reconcile_actions=actions,
        )
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)

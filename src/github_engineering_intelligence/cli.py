"""``gei`` command line interface."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path

from github_engineering_intelligence.config import Settings, load_settings
from github_engineering_intelligence.ingestion.backfill import backfill_archives, hour_range
from github_engineering_intelligence.ingestion.bronze import (
    ArchiveSource,
    DirectoryArchiveSource,
    HttpArchiveSource,
    IngestOutcome,
    ingest_hour,
)
from github_engineering_intelligence.metadata.executor import SqliteExecutor
from github_engineering_intelligence.metadata.factory import make_metadata
from github_engineering_intelligence.metadata.migrations import (
    apply_migrations,
    assert_schema_current,
    pending_migrations,
)
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.ops.budgets import (
    BudgetExceededError,
    Budgets,
    UploadBudget,
    load_budgets,
)
from github_engineering_intelligence.ops.failpoints import validate_env
from github_engineering_intelligence.ops.lock import (
    LockHeartbeat,
    LockNotAcquired,
    default_owner,
    pipeline_lock,
)
from github_engineering_intelligence.silver.builder import run_silver
from github_engineering_intelligence.silver.duck import connect
from github_engineering_intelligence.silver.equivalence import compare_with_legacy
from github_engineering_intelligence.storage.base import ObjectStore
from github_engineering_intelligence.storage.factory import make_store
from github_engineering_intelligence.timeutil import (
    hour_str,
    parse_iso_z,
    require_full_hour,
    to_naive_utc,
    utcnow,
)

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_LOCKED = 2
EXIT_BUDGET = 3


def _hour(value: str) -> datetime:
    """Accept ``2026-11-01T05``, ``2026-11-01T05:00``, ISO with ``Z`` or an offset."""
    text = value.strip()
    if len(text) == 13:
        text += ":00"
    return require_full_hour(to_naive_utc(parse_iso_z(text)))


def _dates(value: str) -> list[str]:
    return [date.fromisoformat(part.strip()).isoformat() for part in value.split(",") if part]


def _git_sha() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def _run_id(kind: str) -> str:
    return f"{kind}-{utcnow():%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"


class Context:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.budgets: Budgets = load_budgets(settings.budgets_path)
        self.meta: MetadataStore = make_metadata(settings)
        self.meta.processing_stale_after = timedelta(minutes=self.budgets.stale_processing_minutes)
        self._store: ObjectStore | None = None
        # Renew the lease three times per TTL so a long manual command never outlives it.
        self.heartbeat_interval = self.budgets.lock_ttl_minutes * 60 / 3
        self._heartbeat: LockHeartbeat | None = None

    def check_lock(self) -> None:
        """Raise ``LockLost`` if the lease of the current locked run was taken over."""
        if self._heartbeat is not None:
            self._heartbeat.check()

    @property
    def store(self) -> ObjectStore:
        if self._store is None:
            self._store = make_store(self.settings)
        return self._store

    def ready(self) -> None:
        assert_schema_current(self.meta.ex)

    def locked_run(
        self,
        trigger: str,
        kind: str,
        body: Callable[[str, UploadBudget], tuple[int, dict]],
    ) -> int:
        """Run ``body`` under the pipeline lock, recording a pipeline_runs row."""
        self.ready()
        owner = default_owner()
        ttl = timedelta(minutes=self.budgets.lock_ttl_minutes)
        run_id = _run_id(kind)
        try:
            with (
                pipeline_lock(self.meta, owner, ttl) as handle,
                LockHeartbeat(handle, self.heartbeat_interval) as heartbeat,
            ):
                self._heartbeat = heartbeat
                self.meta.start_run(run_id, trigger, _git_sha())
                recovered = self.meta.recover_stale_processing(
                    timedelta(minutes=self.budgets.stale_processing_minutes)
                )
                if recovered:
                    print(f"recovered stale processing archives: {recovered}")
                try:
                    budget = UploadBudget.from_store(self.budgets, self.store)
                    code, stats = body(run_id, budget)
                    heartbeat.check()  # do not record success for work done without the lock
                except BudgetExceededError as error:
                    self.meta.finish_run(run_id, "stopped_budget", {}, str(error))
                    print(f"stopped by budget: {error}", file=sys.stderr)
                    return EXIT_BUDGET
                except BaseException as error:
                    self.meta.finish_run(run_id, "failed", {}, f"{type(error).__name__}: {error}")
                    raise
                if budget.warnings:
                    stats["budget_warnings"] = budget.warnings
                status = "succeeded" if code == EXIT_OK else "failed"
                self.meta.finish_run(run_id, status, stats)
                return code
        except LockNotAcquired as error:
            print(f"skipped: {error}", file=sys.stderr)
            return EXIT_LOCKED
        finally:
            self._heartbeat = None


def _ingest_many(
    ctx: Context,
    hours: Sequence[datetime],
    source: ArchiveSource,
    *,
    force_recheck: bool,
    dry_run: bool,
    budget: UploadBudget,
) -> list[IngestOutcome]:
    owner = default_owner()
    outcomes = []
    for hour in hours:
        ctx.check_lock()
        outcome = ingest_hour(
            hour,
            store=ctx.store,
            meta=ctx.meta,
            settings=ctx.settings,
            source=source,
            owner=owner,
            force_recheck=force_recheck,
            dry_run=dry_run,
            budget=budget,
            min_valid_line_ratio=ctx.budgets.min_valid_line_ratio,
        )
        print(f"{outcome.hour} {outcome.status}" + (f": {outcome.error}" if outcome.error else ""))
        outcomes.append(outcome)
    return outcomes


def _summary(outcomes: Sequence[IngestOutcome]) -> dict:
    stats: dict[str, int] = {}
    for outcome in outcomes:
        stats[outcome.status] = stats.get(outcome.status, 0) + 1
    return stats


# ---------------------------------------------------------------------------- commands
def cmd_db_migrate(args, settings: Settings) -> int:
    if settings.metadata_backend != "sqlite":
        ctx = Context(settings)
        pending = pending_migrations(ctx.meta.ex)
        print(
            "D1 migrations are applied with wrangler: "
            "`pnpm -C worker exec wrangler d1 migrations apply gei-metadata --remote`"
        )
        print(f"pending: {pending}")
        return EXIT_OK if not pending else EXIT_FAILURE
    executor = SqliteExecutor(settings.sqlite_path)
    applied = apply_migrations(executor)
    print(f"applied: {applied}" if applied else "schema is up to date")
    return EXIT_OK


def cmd_ingest(args, settings: Settings) -> int:
    ctx = Context(settings)
    hour = _hour(args.hour)

    def body(run_id: str, budget: UploadBudget) -> tuple[int, dict]:
        outcomes = _ingest_many(
            ctx,
            [hour],
            HttpArchiveSource(),
            force_recheck=args.force,
            dry_run=False,
            budget=budget,
        )
        ok = outcomes[0].status in ("success", "unchanged", "skipped")
        return (EXIT_OK if ok else EXIT_FAILURE), _summary(outcomes)

    return ctx.locked_run("manual", "ingest", body)


def cmd_ingest_dir(args, settings: Settings) -> int:
    ctx = Context(settings)
    source = DirectoryArchiveSource(Path(args.source))
    hours = source.available_hours()
    if args.start:
        hours = [h for h in hours if h >= _hour(args.start)]
    if args.end:
        hours = [h for h in hours if h < _hour(args.end)]
    limit = args.max_archives or ctx.budgets.max_archives_backfill
    if len(hours) > limit:
        print(f"{len(hours)} archives found, above the limit {limit}", file=sys.stderr)
        return EXIT_FAILURE
    if not hours:
        print("no archives found", file=sys.stderr)
        return EXIT_FAILURE

    def body(run_id: str, budget: UploadBudget) -> tuple[int, dict]:
        outcomes = _ingest_many(
            ctx, hours, source, force_recheck=True, dry_run=args.dry_run, budget=budget
        )
        stats = _summary(outcomes)
        print(json.dumps(stats, sort_keys=True))
        failed = stats.get("failed", 0) + stats.get("missing", 0)
        return (EXIT_FAILURE if failed else EXIT_OK), stats

    return ctx.locked_run("manual", "ingest-dir", body)


def cmd_backfill(args, settings: Settings) -> int:
    ctx = Context(settings)
    start, end = _hour(args.start), _hour(args.end)
    hour_range(start, end)  # validate before taking the lock
    limit = args.max_archives or ctx.budgets.max_archives_backfill

    def body(run_id: str, budget: UploadBudget) -> tuple[int, dict]:
        owner = default_owner()
        source = HttpArchiveSource()

        def ingest(hour: datetime) -> IngestOutcome:
            ctx.check_lock()
            return ingest_hour(
                hour,
                store=ctx.store,
                meta=ctx.meta,
                settings=ctx.settings,
                source=source,
                owner=owner,
                dry_run=args.dry_run,
                budget=budget,
                min_valid_line_ratio=ctx.budgets.min_valid_line_ratio,
            )

        summary = backfill_archives(start, end, max_archives=limit, ingest=ingest)
        return (EXIT_OK if summary.ok else EXIT_FAILURE), asdict(summary)

    return ctx.locked_run("backfill", "backfill", body)


def cmd_bronze_remove(args, settings: Settings) -> int:
    ctx = Context(settings)
    ctx.ready()
    hour = hour_str(_hour(args.hour))
    if not ctx.meta.mark_archive_removed(hour, "removed by operator"):
        print(f"archive {hour} not found or currently processing", file=sys.stderr)
        return EXIT_FAILURE
    print(f"archive {hour} marked missing; run `gei silver run` to drop its rows")
    return EXIT_OK


def cmd_silver_run(args, settings: Settings) -> int:
    ctx = Context(settings)
    repair = _dates(args.repair_dates) if args.repair_dates else []

    def body(run_id: str, budget: UploadBudget) -> tuple[int, dict]:
        result = run_silver(
            settings,
            ctx.store,
            ctx.meta,
            run_id=run_id,
            repair_dates=repair,
            dry_run=args.dry_run,
            budget=budget,
        )
        stats = asdict(result)
        print(json.dumps(stats, sort_keys=True))
        return EXIT_OK, stats

    return ctx.locked_run("repair" if repair else "manual", "silver", body)


def cmd_verify_equivalence(args, settings: Settings) -> int:
    ctx = Context(settings)
    ctx.ready()
    work = Path(settings.work_dir) / f"equivalence-{uuid.uuid4().hex[:8]}"
    try:
        partitions = ctx.meta.get_silver_partitions()
        for event_date, record in sorted(partitions.items()):
            if record.object_key:
                ctx.store.get_to_file(
                    record.object_key, work / f"event_date={event_date}" / "part.parquet"
                )
        if not any(r.object_key for r in partitions.values()):
            print("no silver partitions recorded", file=sys.stderr)
            return EXIT_FAILURE
        con = connect(settings)
        try:
            report = compare_with_legacy(con, work, Path(args.legacy_silver))
            quarantine: dict[str, int] = {}
            q_files = []
            for t in ctx.meta.get_transformations().values():
                if t.quarantine_key:
                    local = work / "quarantine" / t.quarantine_key
                    ctx.store.get_to_file(t.quarantine_key, local)
                    q_files.append(local)
            if q_files:
                paths = ", ".join("'" + str(p).replace("'", "''") + "'" for p in q_files)
                for reason, rows in con.execute(
                    f"SELECT rejection_reason, count(*) FROM read_parquet([{paths}]) "
                    "GROUP BY 1 ORDER BY 1"
                ).fetchall():
                    quarantine[reason] = int(rows)
        finally:
            con.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    output = asdict(report)
    output["new_rows"] = report.new_rows
    output["legacy_rows"] = report.legacy_rows
    output["quarantine_by_reason"] = quarantine
    print(json.dumps(output, sort_keys=True, indent=2))
    return EXIT_OK if report.ok else EXIT_FAILURE


def cmd_gold_run(args, settings: Settings) -> int:
    from github_engineering_intelligence.gold.runner import run_gold

    ctx = Context(settings)

    def body(run_id: str, budget: UploadBudget) -> tuple[int, dict]:
        result = run_gold(
            settings,
            ctx.store,
            ctx.meta,
            run_id=run_id,
            force_full=args.force_full,
            dry_run=args.dry_run,
            budget=budget,
        )
        stats = asdict(result)
        print(json.dumps(stats, sort_keys=True, default=str))
        return (EXIT_FAILURE if result.status == "cas_lost" else EXIT_OK), stats

    return ctx.locked_run("manual", "gold", body)


def cmd_gold_vars(args, settings: Settings) -> int:
    """Print the dbt ``--vars`` JSON that Gold runs pass to dbt (for ``dbt parse`` in CI)."""
    from github_engineering_intelligence.gold.params import load_analytics

    budgets = load_budgets(settings.budgets_path)
    params = load_analytics(settings.analytics_path, budgets.raw)
    print(json.dumps(params.dbt_vars(), sort_keys=True))
    return EXIT_OK


def cmd_pipeline_run(args, settings: Settings) -> int:
    from github_engineering_intelligence.pipeline import run_pipeline

    ctx = Context(settings)
    ctx.ready()
    source = DirectoryArchiveSource(Path(args.source)) if args.source else None
    summary = run_pipeline(
        settings,
        store=ctx.store,
        meta=ctx.meta,
        mode=args.mode,
        source=source,
        start=_hour(args.start) if args.start else None,
        end=_hour(args.end) if args.end else None,
        max_archives=args.max_archives,
        dry_run=args.dry_run,
        budget_minutes=args.budget_minutes,
        repair_dates=_dates(args.repair_dates) if args.repair_dates else (),
        force_gold_full=args.force_gold_full,
        git_sha=_git_sha(),
    )
    print(json.dumps(asdict(summary), sort_keys=True, default=str))
    return summary.exit_code


def cmd_retention(args, settings: Settings) -> int:
    from github_engineering_intelligence.ops.retention import apply_retention, plan_retention

    ctx = Context(settings)
    ctx.ready()
    now = settings.fixed_now or utcnow()
    if not args.apply:
        plan = plan_retention(ctx.store, ctx.meta, ctx.budgets, now)
        print(json.dumps(plan.summary(), sort_keys=True, indent=2))
        if args.verbose:
            for item in plan.deletions:
                print(f"delete {item.layer} {item.key} ({item.reason}, {item.size} bytes)")
        print("dry run: nothing deleted (use --apply)")
        return EXIT_OK

    def body(run_id: str, budget: UploadBudget) -> tuple[int, dict]:
        plan = plan_retention(ctx.store, ctx.meta, ctx.budgets, now)
        report = apply_retention(plan, ctx.store, ctx.meta, apply=True)
        stats = {**plan.summary(), "deleted": len(report.deleted), "errors": report.errors}
        print(json.dumps(stats, sort_keys=True, indent=2))
        return (EXIT_FAILURE if report.errors else EXIT_OK), stats

    return ctx.locked_run("manual", "retention", body)


def cmd_budget_check(args, settings: Settings) -> int:
    from github_engineering_intelligence.ops.budgets import check_upload, measure_storage

    ctx = Context(settings)
    usage = measure_storage(ctx.store)
    decision = check_upload(usage, args.planned_bytes, ctx.budgets)
    out = {
        "usage": {k: {"objects": v[0], "bytes": v[1]} for k, v in usage.items()},
        "level": decision.level,
        "reason": decision.reason,
        "warn_bytes": ctx.budgets.r2_warn_bytes,
        "hard_bytes": ctx.budgets.r2_hard_bytes,
    }
    print(json.dumps(out, sort_keys=True, indent=2))
    return EXIT_BUDGET if decision.level == "hard_stop" else EXIT_OK


def cmd_export_fixture_snapshot(args, settings: Settings) -> int:
    import tempfile

    from github_engineering_intelligence.fixtures import build_fixture_pipeline, export_snapshot

    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        print(f"{out} is not empty; remove it first", file=sys.stderr)
        return EXIT_FAILURE
    with tempfile.TemporaryDirectory(prefix="gei-fixture-") as tmp:
        _, store, meta, result = build_fixture_pipeline(Path(tmp), kind=args.kind)
        try:
            if result.status != "published":
                print(f"fixture gold run ended with {result.status}", file=sys.stderr)
                return EXIT_FAILURE
            keys = export_snapshot(store, out)
        finally:
            meta.ex.close()
    print(json.dumps({"version_id": result.version_id, "objects": len(keys)}, sort_keys=True))
    return EXIT_OK


def cmd_benchmark(args, settings: Settings) -> int:
    from github_engineering_intelligence.ops.benchmark import BenchmarkError, run_benchmark

    work = (
        Path(args.work_dir)
        if args.work_dir
        else (
            Path(settings.work_dir) / f"benchmark-{utcnow():%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
        )
    )
    try:
        result = run_benchmark(
            settings,
            Path(args.bronze_dir),
            work,
            keep=args.keep,
            log=lambda line: print(line, file=sys.stderr),
        )
    except BenchmarkError as error:
        print(f"benchmark failed: {error}", file=sys.stderr)
        return EXIT_FAILURE
    text = json.dumps(result, sort_keys=True, indent=2, default=str)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return EXIT_OK


def cmd_fixtures_bronze(args, settings: Settings) -> int:
    from github_engineering_intelligence.fixtures import write_fixture_source

    paths = write_fixture_source(args.kind, Path(args.out))
    print(f"wrote {len(paths)} archives to {args.out}")
    return EXIT_OK


# ---------------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gei", description="GitHub Engineering Intelligence")
    sub = parser.add_subparsers(dest="command", required=True)

    db = sub.add_parser("db", help="metadata database").add_subparsers(dest="db_cmd", required=True)
    db.add_parser("migrate", help="apply migrations to local SQLite").set_defaults(
        func=cmd_db_migrate
    )

    ingest = sub.add_parser("ingest", help="ingest one GH Archive hour over HTTP")
    ingest.add_argument("--hour", required=True, help="UTC hour, e.g. 2026-11-01T05")
    ingest.add_argument("--force", action="store_true", help="re-check an already ingested hour")
    ingest.set_defaults(func=cmd_ingest)

    ingest_dir = sub.add_parser("ingest-dir", help="import GH Archive files from a directory")
    ingest_dir.add_argument("--source", required=True)
    ingest_dir.add_argument("--start", help="inclusive UTC hour")
    ingest_dir.add_argument("--end", help="exclusive UTC hour")
    ingest_dir.add_argument("--max-archives", type=int)
    ingest_dir.add_argument("--dry-run", action="store_true")
    ingest_dir.set_defaults(func=cmd_ingest_dir)

    backfill = sub.add_parser("backfill", help="download an end-exclusive hour range")
    backfill.add_argument("--start", required=True, help="inclusive UTC hour")
    backfill.add_argument("--end", required=True, help="exclusive UTC hour")
    backfill.add_argument("--max-archives", type=int)
    backfill.add_argument("--dry-run", action="store_true")
    backfill.set_defaults(func=cmd_backfill)

    bronze = sub.add_parser("bronze", help="bronze operations").add_subparsers(
        dest="bronze_cmd", required=True
    )
    remove = bronze.add_parser("remove", help="mark an archive removed (rows leave Silver)")
    remove.add_argument("--hour", required=True)
    remove.set_defaults(func=cmd_bronze_remove)

    silver = sub.add_parser("silver", help="silver operations").add_subparsers(
        dest="silver_cmd", required=True
    )
    silver_run = silver.add_parser("run", help="build Silver incrementally")
    silver_run.add_argument("--repair-dates", help="comma separated YYYY-MM-DD dates to rebuild")
    silver_run.add_argument("--dry-run", action="store_true")
    silver_run.set_defaults(func=cmd_silver_run)

    verify = sub.add_parser("verify-equivalence", help="compare Silver with legacy PySpark output")
    verify.add_argument("--legacy-silver", required=True)
    verify.set_defaults(func=cmd_verify_equivalence)

    gold = sub.add_parser("gold", help="gold operations").add_subparsers(
        dest="gold_cmd", required=True
    )
    gold_run = gold.add_parser("run", help="build and publish a Gold snapshot")
    gold_run.add_argument("--force-full", action="store_true")
    gold_run.add_argument("--dry-run", action="store_true", help="plan only")
    gold_run.set_defaults(func=cmd_gold_run)
    gold.add_parser("vars", help="print the dbt --vars JSON from the config files").set_defaults(
        func=cmd_gold_vars
    )

    pipeline = sub.add_parser("pipeline", help="end-to-end pipeline").add_subparsers(
        dest="pipeline_cmd", required=True
    )
    pipe_run = pipeline.add_parser("run", help="ingest, Silver and Gold under the lock")
    pipe_run.add_argument("--mode", choices=("scheduled", "backfill", "repair"), required=True)
    pipe_run.add_argument("--source", help="read archives from a directory instead of HTTP")
    pipe_run.add_argument("--start", help="inclusive UTC hour (scheduled: initial start)")
    pipe_run.add_argument("--end", help="exclusive UTC hour")
    pipe_run.add_argument("--max-archives", type=int)
    pipe_run.add_argument("--dry-run", action="store_true")
    pipe_run.add_argument("--budget-minutes", type=float)
    pipe_run.add_argument("--repair-dates", help="comma separated YYYY-MM-DD dates")
    pipe_run.add_argument("--force-gold-full", action="store_true")
    pipe_run.set_defaults(func=cmd_pipeline_run)

    retention = sub.add_parser("retention", help="plan (default) or apply object retention")
    retention.add_argument("--apply", action="store_true", help="delete the planned objects")
    retention.add_argument("--verbose", action="store_true")
    retention.set_defaults(func=cmd_retention)

    budget = sub.add_parser("budget", help="budgets").add_subparsers(
        dest="budget_cmd", required=True
    )
    budget_check = budget.add_parser("check", help="storage usage versus budgets")
    budget_check.add_argument("--planned-bytes", type=int, default=0)
    budget_check.set_defaults(func=cmd_budget_check)

    snapshot = sub.add_parser(
        "export-fixture-snapshot", help="deterministic Gold snapshot from the synthetic fixture"
    )
    snapshot.add_argument("--out", required=True)
    snapshot.add_argument("--kind", choices=("synthetic", "events"), default="synthetic")
    snapshot.set_defaults(func=cmd_export_fixture_snapshot)

    bench = sub.add_parser(
        "benchmark",
        help="time ingest, Silver, Gold full rebuild and a no-op rerun on a fresh local store",
    )
    bench.add_argument("--bronze-dir", required=True, help="GH Archive files (read only)")
    bench.add_argument("--work-dir", help="new or empty directory for the benchmark store")
    bench.add_argument("--out", help="also write the JSON result to this file")
    bench.add_argument("--keep", action="store_true", help="keep the benchmark store")
    bench.set_defaults(func=cmd_benchmark)

    fixtures = sub.add_parser("fixtures", help="fixture data").add_subparsers(
        dest="fixtures_cmd", required=True
    )
    fx_bronze = fixtures.add_parser("bronze", help="write fixture GH Archive files")
    fx_bronze.add_argument("--kind", choices=("synthetic", "events"), required=True)
    fx_bronze.add_argument("--out", required=True)
    fx_bronze.set_defaults(func=cmd_fixtures_bronze)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv(override=False)
    except ImportError:  # pragma: no cover - dependency is declared
        pass
    args = build_parser().parse_args(argv)
    try:
        validate_env()
        settings = load_settings()
        return int(args.func(args, settings))
    except ValueError as error:
        print(f"Invalid input: {error}", file=sys.stderr)
        return EXIT_FAILURE
    except Exception as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())

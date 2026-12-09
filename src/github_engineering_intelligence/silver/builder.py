"""Incremental Silver build (plan section 4, corrections C6-C9).

For every affected event date the new partition is

    dedup( (stored winners + stored duplicates of that date)
           minus rows of archives being reprocessed or removed
           plus valid rows parsed from new / modified / repaired archives )

with a global, deterministic dedup (earliest ``archive_hour``, then ``source_line``). Keeping
the dedup losers in ``silver/duplicates`` makes this equal to a full rebuild even when the
winning archive is later modified or removed, without re-reading old bronze.

Objects are immutable and content-addressed; metadata (``silver_partitions``) is the
current pointer, committed in one batch after all uploads succeed.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import duckdb

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.ingestion.archive import sha256_file
from github_engineering_intelligence.ingestion.downloader import archive_filename
from github_engineering_intelligence.metadata.models import (
    ArchiveRecord,
    QualityResult,
    SilverPartitionRecord,
    TransformationRecord,
)
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.ops.budgets import UploadBudget
from github_engineering_intelligence.ops.failpoints import failpoint
from github_engineering_intelligence.silver.duck import connect, single_threaded
from github_engineering_intelligence.silver.parse import ParseStats, load_archive
from github_engineering_intelligence.silver.planner import detect_changes, plan_partitions
from github_engineering_intelligence.silver.quality import dedup_sql
from github_engineering_intelligence.silver.schema import (
    QUARANTINE_EXTRA,
    SILVER_SCHEMA_VERSION,
    column_list,
    silver_table_ddl,
)
from github_engineering_intelligence.storage.base import ObjectStore, PreconditionFailedError
from github_engineering_intelligence.storage.keys import (
    quarantine_key,
    silver_duplicates_key,
    silver_partition_key,
)
from github_engineering_intelligence.timeutil import hour_str, parse_hour

MAX_CROSS_PARTITION_EXPANSIONS = 3
PARQUET_OPTIONS = "FORMAT parquet, COMPRESSION zstd"


class SilverError(RuntimeError):
    pass


class ReconciliationError(SilverError):
    pass


class CrossPartitionConflictError(SilverError):
    pass


class RepairRequiresBronzeError(SilverError):
    """repair_requires_bronze: a repaired date needs archives whose bronze was deleted."""


class SchemaUpgradeRequiresBronzeError(SilverError):
    """schema_upgrade_requires_bronze: reprocessing needs bronze deleted by retention."""


class PartitionUnavailableError(SilverError):
    pass


@dataclass(frozen=True)
class SilverResult:
    affected_dates: list[str] = field(default_factory=list)
    partitions_written: int = 0
    raw: int = 0
    valid: int = 0
    quarantined: int = 0
    duplicates: int = 0
    removed_archives: list[str] = field(default_factory=list)
    cross_partition_expansions: int = 0


@dataclass
class _Upload:
    key: str
    path: Path
    size: int


def _date_literal(value: str) -> str:
    return f"DATE '{date.fromisoformat(value).isoformat()}'"


def _path_list(paths: Sequence[Path]) -> str:
    quoted = ", ".join("'" + str(p).replace("'", "''") + "'" for p in paths)
    return f"[{quoted}]"


def _filename(hour: str) -> str:
    return archive_filename(parse_hour(hour))


def _write_parquet(
    con: duckdb.DuckDBPyConnection, settings: Settings, select_sql: str, path: Path
) -> tuple[str, int]:
    path.parent.mkdir(parents=True, exist_ok=True)
    target = str(path).replace("'", "''")
    with single_threaded(con, settings.duckdb_threads):
        con.execute(f"COPY ({select_sql}) TO '{target}' ({PARQUET_OPTIONS})")
    return sha256_file(path), path.stat().st_size


def run_silver(
    settings: Settings,
    store: ObjectStore,
    meta: MetadataStore,
    *,
    run_id: str,
    repair_dates: Sequence[str] = (),
    dry_run: bool = False,
    budget: UploadBudget | None = None,
    log=print,
) -> SilverResult:
    archives: dict[str, ArchiveRecord] = {a.archive_hour: a for a in meta.list_archives()}
    transformations = meta.get_transformations()
    partitions = meta.get_silver_partitions()
    changes = detect_changes(archives, transformations, SILVER_SCHEMA_VERSION)

    repair = sorted({date.fromisoformat(d).isoformat() for d in repair_dates})
    in_flight = set(changes.new) | set(changes.modified)
    repair_archives = sorted(
        hour
        for hour, record in transformations.items()
        if set(record.event_dates) & set(repair)
        and hour not in in_flight
        and archives.get(hour) is not None
        and archives[hour].status == "success"
    )
    if not changes.has_changes and not repair:
        return SilverResult()

    reprocess = sorted(in_flight | set(repair_archives))
    for hour in reprocess:
        record = archives[hour]
        if record.object_deleted_at is not None or not record.object_key:
            if hour in repair_archives:
                raise RepairRequiresBronzeError(f"repair_requires_bronze: {hour}")
            raise SchemaUpgradeRequiresBronzeError(f"schema_upgrade_requires_bronze: {hour}")

    work = Path(settings.work_dir) / f"silver-{run_id}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    con = connect(settings)
    try:
        return _build(
            settings,
            store,
            meta,
            con,
            work,
            run_id=run_id,
            archives=archives,
            transformations=transformations,
            partitions=partitions,
            changes=changes,
            repair=repair,
            repair_archives=repair_archives,
            reprocess=reprocess,
            dry_run=dry_run,
            budget=budget,
            log=log,
        )
    finally:
        con.close()
        shutil.rmtree(work, ignore_errors=True)


def _build(
    settings: Settings,
    store: ObjectStore,
    meta: MetadataStore,
    con: duckdb.DuckDBPyConnection,
    work: Path,
    *,
    run_id: str,
    archives: dict[str, ArchiveRecord],
    transformations: dict[str, TransformationRecord],
    partitions: dict[str, SilverPartitionRecord],
    changes,
    repair: list[str],
    repair_archives: list[str],
    reprocess: list[str],
    dry_run: bool,
    budget: UploadBudget | None,
    log,
) -> SilverResult:
    columns = column_list()

    # 1. Parse new / modified / repaired archives.
    stats: dict[str, ParseStats] = {}
    for hour in reprocess:
        record = archives[hour]
        local = work / "bronze" / _filename(hour)
        store.get_to_file(record.object_key, local)
        if sha256_file(local) != record.content_hash:
            raise ReconciliationError(f"bronze object for {hour} does not match its recorded hash")
        stats[hour] = load_archive(
            con, local, archive_hour=parse_hour(hour), source_file=_filename(hour), table="parsed"
        )
        local.unlink()
    con.execute(silver_table_ddl("parsed", quarantine_columns=True))

    # 2. Plan affected dates (legacy planner; repaired archives count as modified).
    plan = plan_partitions(
        {
            "new": list(changes.new),
            "modified": list(changes.modified) + repair_archives,
            "removed": list(changes.removed),
            "unchanged": list(changes.unchanged),
        },
        {hour: {"event_dates": t.event_dates} for hour, t in transformations.items()},
        {hour: s.event_dates for hour, s in stats.items()},
    )
    affected = set(plan["affected_dates"]) | set(repair)
    dropped_files = sorted({_filename(h) for h in reprocess + list(changes.removed)})
    reprocess_set = set(reprocess)

    # 3. Load stored rows (winners + duplicates) of affected dates.
    con.execute(silver_table_ddl("base"))
    loaded: set[str] = set()

    def partition_files(event_date: str, folder: str, *, required: bool = True) -> list[Path]:
        record = partitions.get(event_date)
        if record is None:
            return []
        if required and set(record.source_archives) <= reprocess_set:
            # Every stored row comes from an archive being re-parsed: rebuild from bronze
            # only (this is what lets a repair recover a lost or deleted object).
            return []
        if record.object_deleted_at is not None:
            if not required:
                return []
            raise PartitionUnavailableError(
                f"silver partition {event_date} was deleted by retention; it can only be "
                "rebuilt by repairing all of its archives from bronze"
            )
        files = []
        for key in (record.object_key, record.duplicates_key):
            if key:
                local = work / folder / key
                if not local.exists():
                    store.get_to_file(key, local)
                files.append(local)
        return files

    def load_dates(dates: set[str]) -> None:
        for event_date in sorted(dates - loaded):
            files = partition_files(event_date, "base")
            if files:
                con.execute(
                    f"INSERT INTO base SELECT {columns} FROM read_parquet({_path_list(files)})"
                )
            loaded.add(event_date)

    load_dates(affected)
    con.execute(
        f"CREATE TABLE new_rows AS SELECT {columns} FROM parsed WHERE rejection_reason IS NULL"
    )

    # 4. Cross-partition duplicate protection (event_date +/- 1 day, see C9).
    expansions = 0
    for iteration in range(MAX_CROSS_PARTITION_EXPANSIONS + 1):
        neighbours = set()
        for event_date in affected:
            day = date.fromisoformat(event_date)
            for delta in (-1, 1):
                candidate = (day + timedelta(days=delta)).isoformat()
                if candidate not in affected and candidate in partitions:
                    neighbours.add(candidate)
        conflicts = set()
        for neighbour in sorted(neighbours):
            files = partition_files(neighbour, "neighbours", required=False)
            if not files:
                continue
            hit = con.execute(
                f"""
                SELECT count(*) FROM read_parquet({_path_list(files)})
                WHERE event_id IN (SELECT event_id FROM base UNION SELECT event_id FROM new_rows)
                """
            ).fetchone()
            if hit and hit[0]:
                conflicts.add(neighbour)
        if not conflicts:
            break
        if iteration == MAX_CROSS_PARTITION_EXPANSIONS:
            raise CrossPartitionConflictError(
                f"event ids still shared with partitions {sorted(conflicts)} after "
                f"{MAX_CROSS_PARTITION_EXPANSIONS} expansions"
            )
        log(f"cross-partition duplicates: adding dates {sorted(conflicts)}")
        expansions += len(conflicts)
        affected |= conflicts
        load_dates(conflicts)

    # 5. Global deterministic dedup over the rewritten set.
    dropped_sql = ", ".join("'" + f + "'" for f in dropped_files) or "NULL"
    con.execute(
        f"""
        CREATE TABLE combined AS
        SELECT {columns} FROM base WHERE source_file NOT IN ({dropped_sql})
        UNION ALL
        SELECT {columns} FROM new_rows
        """
    )
    outside = con.execute(
        "SELECT count(*) FROM combined WHERE CAST(event_date AS VARCHAR) NOT IN "
        f"(SELECT unnest({sorted(affected)!r}::VARCHAR[]))"
    ).fetchone()
    if outside and outside[0]:
        raise ReconciliationError(f"{outside[0]} rows fall outside the affected dates")
    con.execute(f"CREATE TABLE ranked AS {dedup_sql('combined')}")

    # 6. Reconciliation.
    kept_base = con.execute(
        f"SELECT count(*) FROM base WHERE source_file NOT IN ({dropped_sql})"
    ).fetchone()[0]
    new_count = con.execute("SELECT count(*) FROM new_rows").fetchone()[0]
    ranked_count = con.execute("SELECT count(*) FROM ranked").fetchone()[0]
    if ranked_count != kept_base + new_count:
        raise ReconciliationError("winners + duplicates != stored rows kept + new rows")

    per_file = {
        row[0]: (int(row[1]), int(row[2]))
        for row in con.execute(
            """
            SELECT source_file,
                   count(*) FILTER (WHERE dup_rank = 1),
                   count(*) FILTER (WHERE dup_rank > 1)
            FROM ranked GROUP BY source_file
            """
        ).fetchall()
    }
    quality: list[QualityResult] = []
    totals = {"raw": 0, "valid": 0, "quarantined": 0, "clean": 0, "duplicates": 0}
    for hour, s in stats.items():
        winners, losers = per_file.get(_filename(hour), (0, 0))
        if s.raw != s.valid + s.quarantined or s.valid != winners + losers:
            raise ReconciliationError(
                f"{hour}: raw={s.raw} valid={s.valid} quarantined={s.quarantined} "
                f"clean={winners} duplicates={losers}"
            )
        totals["raw"] += s.raw
        totals["valid"] += s.valid
        totals["quarantined"] += s.quarantined
        totals["clean"] += winners
        totals["duplicates"] += losers
        quality.append(
            QualityResult(
                "archive",
                hour,
                "silver_reconciliation",
                "pass",
                observed=s.raw,
                expected=winners + s.quarantined + losers,
                details={
                    "raw": s.raw,
                    "clean": winners,
                    "invalid": s.quarantined,
                    "duplicates": losers,
                },
            )
        )
        by_reason = {
            str(reason): int(count)
            for reason, count in con.execute(
                "SELECT rejection_reason, count(*) FROM parsed "
                "WHERE source_file = ? AND rejection_reason IS NOT NULL GROUP BY 1 ORDER BY 1",
                [_filename(hour)],
            ).fetchall()
        }
        quality.append(
            QualityResult(
                "archive",
                hour,
                "quarantined_rows",
                "warn" if s.quarantined else "pass",
                observed=s.quarantined,
                expected=0,
                details={"by_reason": by_reason},
            )
        )
    if totals["raw"] != totals["clean"] + totals["quarantined"] + totals["duplicates"]:
        raise ReconciliationError("run: raw != clean + invalid + duplicate")

    # 7. Write partition, duplicates and quarantine objects.
    uploads: list[_Upload] = []
    partition_records: list[SilverPartitionRecord] = []
    for event_date in sorted(affected):
        literal = _date_literal(event_date)
        counts = con.execute(
            f"""
            SELECT count(*) FILTER (WHERE dup_rank = 1), count(*) FILTER (WHERE dup_rank > 1)
            FROM ranked WHERE event_date = {literal}
            """
        ).fetchone()
        winners, losers = int(counts[0]), int(counts[1])
        previous = partitions.get(event_date)
        if previous is None and winners == 0 and losers == 0:
            continue
        object_key = content_hash = duplicates_key = None
        day = date.fromisoformat(event_date)
        if winners:
            path = work / "out" / f"events-{event_date}.parquet"
            content_hash, size = _write_parquet(
                con,
                settings,
                f"SELECT {columns} FROM ranked WHERE event_date = {literal} AND dup_rank = 1 "
                "ORDER BY event_at, event_id, archive_hour, source_line",
                path,
            )
            object_key = silver_partition_key(day, content_hash)
            uploads.append(_Upload(object_key, path, size))
        if losers:
            path = work / "out" / f"duplicates-{event_date}.parquet"
            dup_hash, size = _write_parquet(
                con,
                settings,
                f"SELECT {columns} FROM ranked WHERE event_date = {literal} AND dup_rank > 1 "
                "ORDER BY event_id, archive_hour, source_line",
                path,
            )
            duplicates_key = silver_duplicates_key(day, dup_hash)
            uploads.append(_Upload(duplicates_key, path, size))
        sources = [
            hour_str(row[0])
            for row in con.execute(
                f"SELECT DISTINCT archive_hour FROM ranked WHERE event_date = {literal} ORDER BY 1"
            ).fetchall()
        ]
        if (
            previous is not None
            and previous.object_deleted_at is None
            and previous.object_key == object_key
            and previous.duplicates_key == duplicates_key
            and previous.schema_version == SILVER_SCHEMA_VERSION
        ):
            continue  # identical content: keep the current version
        partition_records.append(
            SilverPartitionRecord(
                event_date=event_date,
                object_key=object_key,
                row_count=winners,
                content_hash=content_hash,
                duplicates_key=duplicates_key,
                duplicate_row_count=losers,
                version=(previous.version + 1) if previous else 1,
                schema_version=SILVER_SCHEMA_VERSION,
                source_archives=sources,
            )
        )
        quality.append(
            QualityResult(
                "partition",
                event_date,
                "partition_rows",
                "pass",
                observed=winners,
                expected=None,
                details={"duplicates": losers, "sources": len(sources)},
            )
        )

    quarantine_columns = columns + ", " + ", ".join(name for name, _ in QUARANTINE_EXTRA)
    transformation_records: list[TransformationRecord] = []
    for hour, s in stats.items():
        q_key = None
        if s.quarantined:
            path = work / "out" / f"quarantine-{hour[:13]}.parquet"
            q_hash, size = _write_parquet(
                con,
                settings,
                f"SELECT {quarantine_columns} FROM parsed WHERE source_file = "
                f"'{_filename(hour)}' AND rejection_reason IS NOT NULL ORDER BY source_line",
                path,
            )
            q_key = quarantine_key(parse_hour(hour), q_hash)
            uploads.append(_Upload(q_key, path, size))
        transformation_records.append(
            TransformationRecord(
                archive_hour=hour,
                content_hash=archives[hour].content_hash or "",
                silver_version=SILVER_SCHEMA_VERSION,
                event_dates=s.event_dates,
                raw_count=s.raw,
                valid_count=s.valid,
                quarantined_count=s.quarantined,
                duplicate_count=per_file.get(_filename(hour), (0, 0))[1],
                quarantine_key=q_key,
                run_id=run_id,
            )
        )

    result = SilverResult(
        affected_dates=sorted(affected),
        partitions_written=len(partition_records),
        raw=totals["raw"],
        valid=totals["valid"],
        quarantined=totals["quarantined"],
        duplicates=totals["duplicates"],
        removed_archives=list(changes.removed),
        cross_partition_expansions=expansions,
    )
    if dry_run:
        return result

    # 8. Upload (immutable, content-addressed), then commit metadata in one batch.
    pending = [u for u in uploads if store.head(u.key) is None]
    if budget is not None and pending:
        budget.reserve(sum(u.size for u in pending))
    for upload in pending:
        try:
            store.put_if_absent(
                upload.key, upload.path, content_type="application/vnd.apache.parquet"
            )
        except PreconditionFailedError:
            pass  # same content already stored by an earlier attempt
    failpoint("after_silver_upload")
    meta.commit_silver(
        partition_records,
        transformation_records,
        list(changes.removed),
        {hour: s.event_dates for hour, s in stats.items()},
        quality,
        run_id,
    )
    return result

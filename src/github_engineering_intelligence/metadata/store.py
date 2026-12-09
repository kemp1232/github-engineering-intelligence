"""Metadata state machine over a SqlExecutor (SQLite or D1).

D1 has no interactive transactions, so every state transition is a single guarded UPDATE
(compare-and-set on status / attempt / version) and multi-row commits use ``batch``.
Ordering rule: objects are written to storage first, then recorded here; orphans are
cleaned up by retention.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Literal

from github_engineering_intelligence.metadata.executor import SqlExecutor, chunk_params
from github_engineering_intelligence.metadata.models import (
    ArchiveRecord,
    CoverageWeekRow,
    PublicationRecord,
    QualityResult,
    RunRecord,
    SilverPartitionRecord,
    StorageUsageRow,
    TransformationRecord,
    dumps,
)
from github_engineering_intelligence.timeutil import iso_z, utcnow


class MetadataError(RuntimeError):
    pass


class ArchiveBusyError(MetadataError):
    """Another worker holds a fresh ``processing`` lease on the archive."""


class StaleAttemptError(MetadataError):
    """A completion did not match the current processing attempt (lost the lease)."""


class MetadataConflictError(MetadataError):
    pass


STALE_RECOVERED_MESSAGE = "stale processing recovered"


class MetadataStore:
    def __init__(
        self,
        ex: SqlExecutor,
        clock: Callable[[], datetime] = utcnow,
        *,
        processing_stale_after: timedelta = timedelta(minutes=90),
    ) -> None:
        self.ex = ex
        self.clock = clock
        self.processing_stale_after = processing_stale_after

    def _now(self) -> str:
        return iso_z(self.clock())

    # ================================================================ archives
    def get_archive(self, hour: str) -> ArchiveRecord | None:
        rows = self.ex.query("SELECT * FROM archives WHERE archive_hour = ?", [hour])
        return ArchiveRecord.from_row(rows[0]) if rows else None

    def list_archives(
        self,
        *,
        statuses: Sequence[str] | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> list[ArchiveRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if statuses:
            clauses.append(f"status IN ({','.join('?' for _ in statuses)})")
            params.extend(statuses)
        if start is not None:
            clauses.append("archive_hour >= ?")
            params.append(start)
        if end is not None:
            clauses.append("archive_hour < ?")
            params.append(end)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.ex.query(f"SELECT * FROM archives{where} ORDER BY archive_hour", params)
        return [ArchiveRecord.from_row(row) for row in rows]

    def begin_archive(self, hour: str, source_url: str, owner: str) -> int:
        """Move an archive to ``processing`` and return the attempt number.

        Refuses while another fresh ``processing`` attempt exists. The previous object
        fields are kept: they describe the last verified object, which is still stored.
        """
        now = self.clock()
        stale_before = iso_z(now - self.processing_stale_after)
        changes = self.ex.execute(
            """
            INSERT INTO archives (archive_hour, source_url, status, attempt_count,
                                  lease_owner, updated_at)
            VALUES (?, ?, 'processing', 1, ?, ?)
            ON CONFLICT(archive_hour) DO UPDATE SET
                status = 'processing',
                attempt_count = archives.attempt_count + 1,
                error_message = NULL,
                source_url = excluded.source_url,
                lease_owner = excluded.lease_owner,
                updated_at = excluded.updated_at
            WHERE archives.status <> 'processing' OR archives.updated_at < ?
            """,
            [hour, source_url, owner, iso_z(now), stale_before],
        )
        if changes != 1:
            raise ArchiveBusyError(f"archive {hour} is being processed by another worker")
        record = self.get_archive(hour)
        if record is None or record.lease_owner != owner or record.status != "processing":
            raise ArchiveBusyError(f"archive {hour} lease was taken by another worker")
        return record.attempt_count

    def complete_archive_success(
        self,
        hour: str,
        attempt: int,
        object_key: str,
        content_hash: str,
        size_bytes: int,
        line_count: int,
    ) -> None:
        now = self._now()
        changes = self.ex.execute(
            """
            UPDATE archives SET status = 'success', object_key = ?, content_hash = ?,
                size_bytes = ?, line_count = ?, error_message = NULL, lease_owner = NULL,
                ingested_at = ?, object_deleted_at = NULL, updated_at = ?
            WHERE archive_hour = ? AND status = 'processing' AND attempt_count = ?
            """,
            [object_key, content_hash, size_bytes, line_count, now, now, hour, attempt],
        )
        if changes != 1:
            raise StaleAttemptError(f"archive {hour} attempt {attempt} is no longer current")

    def complete_archive_failure(
        self, hour: str, attempt: int, status: Literal["missing", "failed"], error: str
    ) -> None:
        if status not in ("missing", "failed"):
            raise ValueError(f"invalid failure status {status!r}")
        changes = self.ex.execute(
            """
            UPDATE archives SET status = ?, error_message = ?, lease_owner = NULL,
                updated_at = ?
            WHERE archive_hour = ? AND status = 'processing' AND attempt_count = ?
            """,
            [status, error[:2000], self._now(), hour, attempt],
        )
        if changes != 1:
            raise StaleAttemptError(f"archive {hour} attempt {attempt} is no longer current")

    def mark_archive_removed(self, hour: str, reason: str) -> bool:
        """Operator removal: the archive's rows are dropped from Silver on the next run."""
        changes = self.ex.execute(
            """
            UPDATE archives SET status = 'missing', error_message = ?, lease_owner = NULL,
                updated_at = ?
            WHERE archive_hour = ? AND status <> 'processing'
            """,
            [reason, self._now(), hour],
        )
        return changes == 1

    def recover_stale_processing(self, older_than: timedelta) -> list[str]:
        cutoff = iso_z(self.clock() - older_than)
        rows = self.ex.query(
            "SELECT archive_hour FROM archives WHERE status = 'processing' AND updated_at < ? "
            "ORDER BY archive_hour",
            [cutoff],
        )
        hours = [row["archive_hour"] for row in rows]
        if hours:
            self.ex.execute(
                """
                UPDATE archives SET status = 'failed', error_message = ?, lease_owner = NULL,
                    updated_at = ?
                WHERE status = 'processing' AND updated_at < ?
                """,
                [STALE_RECOVERED_MESSAGE, self._now(), cutoff],
            )
        return hours

    def mark_bronze_deleted(self, hours: Sequence[str]) -> None:
        now = self._now()
        for chunk in chunk_params(list(hours), 90):
            placeholders = ",".join("?" for _ in chunk)
            self.ex.execute(
                f"UPDATE archives SET object_deleted_at = ?, updated_at = ? "
                f"WHERE archive_hour IN ({placeholders})",
                [now, now, *chunk],
            )

    # ================================================================ silver
    def get_transformations(self) -> dict[str, TransformationRecord]:
        rows = self.ex.query("SELECT * FROM archive_transformations ORDER BY archive_hour")
        return {row["archive_hour"]: TransformationRecord.from_row(row) for row in rows}

    def get_silver_partitions(self) -> dict[str, SilverPartitionRecord]:
        rows = self.ex.query("SELECT * FROM silver_partitions ORDER BY event_date")
        return {row["event_date"]: SilverPartitionRecord.from_row(row) for row in rows}

    def commit_silver(
        self,
        partitions: Sequence[SilverPartitionRecord],
        transformations: Sequence[TransformationRecord],
        removed_hours: Sequence[str],
        archive_event_dates: Mapping[str, list[str]],
        quality: Sequence[QualityResult],
        run_id: str,
    ) -> None:
        """Record a Silver run in one atomic batch (after its objects were uploaded)."""
        now = self._now()
        statements: list[tuple[str, Sequence[Any]]] = []
        for p in partitions:
            statements.append(
                (
                    """
                    INSERT INTO silver_partitions (event_date, object_key, row_count,
                        content_hash, duplicates_key, duplicate_row_count, version,
                        schema_version, source_archives, object_deleted_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                    ON CONFLICT(event_date) DO UPDATE SET
                        object_key = excluded.object_key,
                        row_count = excluded.row_count,
                        content_hash = excluded.content_hash,
                        duplicates_key = excluded.duplicates_key,
                        duplicate_row_count = excluded.duplicate_row_count,
                        version = excluded.version,
                        schema_version = excluded.schema_version,
                        source_archives = excluded.source_archives,
                        object_deleted_at = NULL,
                        updated_at = excluded.updated_at
                    """,
                    [
                        p.event_date,
                        p.object_key,
                        p.row_count,
                        p.content_hash,
                        p.duplicates_key,
                        p.duplicate_row_count,
                        p.version,
                        p.schema_version,
                        dumps(sorted(p.source_archives)),
                        now,
                    ],
                )
            )
        for t in transformations:
            statements.append(
                (
                    """
                    INSERT OR REPLACE INTO archive_transformations (archive_hour, content_hash,
                        silver_version, event_dates, raw_count, valid_count, quarantined_count,
                        duplicate_count, quarantine_key, run_id, transformed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        t.archive_hour,
                        t.content_hash,
                        t.silver_version,
                        dumps(sorted(t.event_dates)),
                        t.raw_count,
                        t.valid_count,
                        t.quarantined_count,
                        t.duplicate_count,
                        t.quarantine_key,
                        run_id,
                        now,
                    ],
                )
            )
        for hour in removed_hours:
            statements.append(
                ("DELETE FROM archive_transformations WHERE archive_hour = ?", [hour])
            )
        for hour, dates in sorted(archive_event_dates.items()):
            statements.append(
                (
                    "UPDATE archives SET event_dates = ? WHERE archive_hour = ?",
                    [dumps(sorted(dates)), hour],
                )
            )
        statements.extend(self._quality_statements(quality, run_id, now))
        self.ex.batch(statements)

    def mark_partitions_folded(self, versions: Mapping[str, int], gold_version_id: str) -> None:
        statements = [
            (
                "UPDATE silver_partitions SET folded_gold_version = ?, folded_version = ? "
                "WHERE event_date = ?",
                [gold_version_id, version, event_date],
            )
            for event_date, version in sorted(versions.items())
        ]
        if statements:
            self.ex.batch(statements)

    def mark_silver_object_deleted(self, dates: Sequence[str]) -> None:
        now = self._now()
        for chunk in chunk_params(list(dates), 90):
            placeholders = ",".join("?" for _ in chunk)
            self.ex.execute(
                f"UPDATE silver_partitions SET object_deleted_at = ?, updated_at = ? "
                f"WHERE event_date IN ({placeholders})",
                [now, now, *chunk],
            )

    # ================================================================ gold
    def record_publication(self, rec: PublicationRecord) -> None:
        self.ex.execute(
            """
            INSERT INTO gold_publications (version_id, previous_version_id, manifest_key,
                manifest_sha256, status, strategy, run_id, created_at, row_counts,
                model_fingerprint, coverage_fingerprint)
            VALUES (?, ?, ?, ?, 'staged', ?, ?, ?, ?, ?, ?)
            """,
            [
                rec.version_id,
                rec.previous_version_id,
                rec.manifest_key,
                rec.manifest_sha256,
                rec.strategy,
                rec.run_id,
                rec.created_at,
                dumps(rec.row_counts),
                rec.model_fingerprint,
                rec.coverage_fingerprint,
            ],
        )

    def set_publication_status(
        self, version_id: str, frm: str, to: str, error: str | None = None
    ) -> bool:
        now = self._now()
        changes = self.ex.execute(
            """
            UPDATE gold_publications SET status = ?,
                error_message = COALESCE(?, error_message),
                validated_at = CASE WHEN ? = 'validated' THEN ? ELSE validated_at END
            WHERE version_id = ? AND status = ?
            """,
            [to, error, to, now, version_id, frm],
        )
        return changes == 1

    def publish(
        self,
        version_id: str,
        previous_version_id: str | None,
        coverage: Sequence[CoverageWeekRow],
        folded: Mapping[str, int],
    ) -> None:
        now = self._now()
        # Every statement is conditional on the target, so a publish of a version that is not
        # validated changes nothing (D1 batches cannot abort on a zero-row UPDATE).
        publishable = (
            "EXISTS (SELECT 1 FROM gold_publications WHERE version_id = ? "
            "AND status IN ('validated', 'published'))"
        )
        published = (
            "EXISTS (SELECT 1 FROM gold_publications WHERE version_id = ? AND status = 'published')"
        )
        statements: list[tuple[str, Sequence[Any]]] = [
            (
                "UPDATE gold_publications SET status = 'superseded' "
                f"WHERE status = 'published' AND version_id <> ? AND {publishable}",
                [version_id, version_id],
            ),
            (
                "UPDATE gold_publications SET status = 'published', published_at = ? "
                "WHERE version_id = ? AND status IN ('validated', 'published')",
                [now, version_id],
            ),
        ]
        for row in coverage:
            statements.append(
                (
                    f"""
                    INSERT OR REPLACE INTO coverage_weeks (week_start, expected_hours,
                        ingested_hours, transformed_hours, verified_hours, verified_pct, status,
                        gold_version_id, updated_at)
                    SELECT ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE {published}
                    """,
                    [
                        row.week_start,
                        row.expected_hours,
                        row.ingested_hours,
                        row.transformed_hours,
                        row.verified_hours,
                        row.verified_pct,
                        row.status,
                        version_id,
                        now,
                        version_id,
                    ],
                )
            )
        for event_date, version in sorted(folded.items()):
            statements.append(
                (
                    "UPDATE silver_partitions SET folded_gold_version = ?, folded_version = ? "
                    f"WHERE event_date = ? AND {published}",
                    [version_id, version, event_date, version_id],
                )
            )
        changes = self.ex.batch(statements)
        if changes[1] != 1:
            raise MetadataConflictError(f"publication {version_id} was not in a publishable state")

    def get_published(self) -> PublicationRecord | None:
        rows = self.ex.query("SELECT * FROM gold_publications WHERE status = 'published'")
        return PublicationRecord.from_row(rows[0]) if rows else None

    def get_publication(self, version_id: str) -> PublicationRecord | None:
        rows = self.ex.query("SELECT * FROM gold_publications WHERE version_id = ?", [version_id])
        return PublicationRecord.from_row(rows[0]) if rows else None

    def list_publications(
        self, limit: int = 20, *, statuses: Sequence[str] | None = None
    ) -> list[PublicationRecord]:
        where, params = "", []
        if statuses:
            where = f" WHERE status IN ({','.join('?' for _ in statuses)})"
            params = list(statuses)
        rows = self.ex.query(
            f"SELECT * FROM gold_publications{where} "
            "ORDER BY created_at DESC, version_id DESC LIMIT ?",
            [*params, int(limit)],
        )
        return [PublicationRecord.from_row(row) for row in rows]

    # ================================================================ runs
    def start_run(self, run_id: str, trigger: str, git_sha: str | None) -> None:
        self.ex.execute(
            "INSERT INTO pipeline_runs (run_id, trigger, status, started_at, git_sha, stats) "
            "VALUES (?, ?, 'running', ?, ?, '{}')",
            [run_id, trigger, self._now(), git_sha],
        )

    def finish_run(
        self, run_id: str, status: str, stats: Mapping[str, Any], error: str | None = None
    ) -> None:
        changes = self.ex.execute(
            "UPDATE pipeline_runs SET status = ?, finished_at = ?, stats = ?, error = ? "
            "WHERE run_id = ? AND status = 'running'",
            [status, self._now(), dumps(dict(stats)), error, run_id],
        )
        if changes != 1:
            raise MetadataConflictError(f"run {run_id} is not running")

    def list_runs(self, limit: int = 20) -> list[RunRecord]:
        rows = self.ex.query(
            "SELECT * FROM pipeline_runs ORDER BY started_at DESC, run_id DESC LIMIT ?",
            [int(limit)],
        )
        return [RunRecord.from_row(row) for row in rows]

    # ================================================================ lock
    def acquire_lock(self, name: str, owner: str, ttl: timedelta) -> bool:
        now = self.clock()
        self.ex.execute(
            """
            INSERT INTO pipeline_lock (name, owner, acquired_at, expires_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET owner = excluded.owner,
                acquired_at = excluded.acquired_at, expires_at = excluded.expires_at
            WHERE pipeline_lock.expires_at < ? OR pipeline_lock.owner = excluded.owner
            """,
            [name, owner, iso_z(now), iso_z(now + ttl), iso_z(now)],
        )
        rows = self.ex.query("SELECT owner FROM pipeline_lock WHERE name = ?", [name])
        return bool(rows) and rows[0]["owner"] == owner

    def renew_lock(self, name: str, owner: str, ttl: timedelta) -> bool:
        changes = self.ex.execute(
            "UPDATE pipeline_lock SET expires_at = ? WHERE name = ? AND owner = ?",
            [iso_z(self.clock() + ttl), name, owner],
        )
        return changes == 1

    def release_lock(self, name: str, owner: str) -> None:
        self.ex.execute("DELETE FROM pipeline_lock WHERE name = ? AND owner = ?", [name, owner])

    # ================================================================ ops
    @staticmethod
    def _quality_statements(
        results: Sequence[QualityResult], run_id: str, now: str
    ) -> list[tuple[str, Sequence[Any]]]:
        return [
            (
                """
                INSERT INTO data_quality_results (run_id, scope, subject, check_name, status,
                    observed, expected, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    run_id,
                    r.scope,
                    r.subject,
                    r.check_name,
                    r.status,
                    r.observed,
                    r.expected,
                    dumps(r.details) if r.details is not None else None,
                    now,
                ],
            )
            for r in results
        ]

    def latest_quality_details(self, check_name: str, scope: str = "archive") -> dict[str, dict]:
        """Details of the most recent result of ``check_name`` per subject."""
        rows = self.ex.query(
            """
            SELECT q.subject, q.details FROM data_quality_results AS q
            WHERE q.scope = ? AND q.check_name = ? AND q.id = (
                SELECT max(id) FROM data_quality_results AS r
                WHERE r.scope = q.scope AND r.check_name = q.check_name
                    AND r.subject = q.subject
            )
            ORDER BY q.subject
            """,
            [scope, check_name],
        )
        out = {}
        for row in rows:
            details = row["details"]
            out[row["subject"]] = json.loads(details) if isinstance(details, str) else details or {}
        return out

    def record_quality(self, results: Sequence[QualityResult], run_id: str = "manual") -> None:
        statements = self._quality_statements(results, run_id, self._now())
        if statements:
            self.ex.batch(statements)

    def record_storage_usage(self, rows: Sequence[StorageUsageRow]) -> None:
        now = self._now()
        statements = [
            (
                "INSERT OR REPLACE INTO storage_usage (captured_at, prefix, object_count, "
                "total_bytes) VALUES (?, ?, ?, ?)",
                [now, r.prefix, r.object_count, r.total_bytes],
            )
            for r in rows
        ]
        if statements:
            self.ex.batch(statements)

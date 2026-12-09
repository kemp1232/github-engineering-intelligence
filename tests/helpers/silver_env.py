"""A local Bronze+Silver environment for Silver tests (local store + SQLite metadata)."""

from __future__ import annotations

import itertools
from datetime import datetime
from pathlib import Path

import duckdb

from github_engineering_intelligence.ingestion.bronze import DirectoryArchiveSource, ingest_hour
from github_engineering_intelligence.ingestion.downloader import archive_filename
from github_engineering_intelligence.silver.builder import SilverResult, run_silver
from github_engineering_intelligence.silver.schema import COLUMN_NAMES
from github_engineering_intelligence.timeutil import hour_str
from helpers.bronze_factory import write_archive

_runs = itertools.count(1)


class SilverEnv:
    # Tiny fixture archives contain deliberate bad lines; the 0.99 production ratio
    # is covered by test_downloader / test_bronze_ingest.
    min_valid_line_ratio = 0.5

    def __init__(self, settings, store, meta, source_dir: Path) -> None:
        self.settings = settings
        self.store = store
        self.meta = meta
        self.source_dir = Path(source_dir)
        self.source = DirectoryArchiveSource(self.source_dir)

    def write(self, hour: datetime, lines: list) -> Path:
        return write_archive(self.source_dir / archive_filename(hour), lines)

    def ingest(self, hour: datetime) -> str:
        outcome = ingest_hour(
            hour,
            store=self.store,
            meta=self.meta,
            settings=self.settings,
            source=self.source,
            owner="test",
            force_recheck=True,
            min_valid_line_ratio=self.min_valid_line_ratio,
        )
        assert outcome.status in ("success", "unchanged"), outcome
        return outcome.status

    def add(self, hour: datetime, lines: list) -> None:
        self.write(hour, lines)
        self.ingest(hour)

    def remove(self, hour: datetime) -> None:
        assert self.meta.mark_archive_removed(hour_str(hour), "removed by operator")

    def run(self, **kwargs) -> SilverResult:
        return run_silver(
            self.settings,
            self.store,
            self.meta,
            run_id=f"run-{next(_runs)}",
            log=lambda s: None,
            **kwargs,
        )

    def _rows(self, keys: list[str]) -> list[tuple]:
        if not keys:
            return []
        con = duckdb.connect()
        try:
            out: list[tuple] = []
            for key in keys:
                path = self.store.root / key
                out.extend(
                    con.execute(
                        f"SELECT {', '.join(COLUMN_NAMES)} FROM read_parquet('{path}')"
                    ).fetchall()
                )
            return sorted(out, key=lambda r: (r[0], r[-2], r[-1]))
        finally:
            con.close()

    def winners(self, event_date: str | None = None) -> list[tuple]:
        parts = self.meta.get_silver_partitions()
        keys = [
            p.object_key
            for d, p in sorted(parts.items())
            if p.object_key and (event_date is None or d == event_date)
        ]
        return self._rows(keys)

    def duplicates(self) -> list[tuple]:
        parts = self.meta.get_silver_partitions()
        return self._rows([p.duplicates_key for _, p in sorted(parts.items()) if p.duplicates_key])

    def winner_ids(self, event_date: str | None = None) -> list[str]:
        return sorted(row[0] for row in self.winners(event_date))

    def winner_by_id(self) -> dict[str, dict]:
        return {row[0]: dict(zip(COLUMN_NAMES, row, strict=True)) for row in self.winners()}

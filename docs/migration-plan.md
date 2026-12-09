# Migration plan: legacy stack to serverless

The legacy stack (last commit before the migration: `70c251c`):

- PySpark built Silver Parquet on local disk.
- A SQLite manifest tracked archives.
- Python loaders copied Silver into ClickHouse.
- dbt-clickhouse built Gold.
- Metabase served dashboards.
- Docker Compose ran ClickHouse and Metabase.

The new stack runs the same logical pipeline on GitHub Actions, R2, D1 and one Cloudflare
Worker. Everything removed remains available in git history.

## Summary

```mermaid
flowchart LR
  subgraph Legacy
    L1[requests downloader<br/>local data/bronze] --> L2[PySpark Silver<br/>local Parquet]
    L2 --> L3[ClickHouse loaders]
    L3 --> L4[dbt-clickhouse Gold]
    L4 --> L5[Metabase]
    LM[(SQLite manifests)]
  end
  subgraph New
    N1[downloader + ObjectStore<br/>R2 bronze/] --> N2[DuckDB Silver<br/>R2 silver/]
    N2 --> N4[dbt-duckdb Gold<br/>temporary DuckDB + R2 state]
    N4 --> N5[Worker API + React SPA]
    NM[(D1 / SQLite<br/>same migrations)]
  end
```

| Kind | What |
|---|---|
| Reused (ported with behavior preserved) | Download retries and validation; manifest status model; end-exclusive aligned backfill; Silver canonical columns; quarantine rules and their order; partition planner; coverage (168 h weeks); the 7 Gold marts with their grains and statuses; all 26 singular dbt tests and the schema tests |
| Replaced | PySpark with DuckDB; local disk with an ObjectStore (filesystem or R2); SQLite manifests with MetadataStore (SQLite or D1); dbt-clickhouse with dbt-duckdb; the checkpoint file with a versioned manifest and CAS pointer; Metabase with React dashboards on a Worker |
| Removed | ClickHouse (DDL, loaders, grants), Metabase, Docker Compose, Spark session, `main.py`, legacy helper scripts |
| Migrated data | None. The new store is built from GH Archive: the 25 local legacy archives were re-ingested for the equivalence check, and production starts with a backfill. |

## Legacy-to-new mapping

| Legacy (70c251c) | New | Notes |
|---|---|---|
| `ingestion/downloader.py` | `ingestion/downloader.py` (rewritten), `ingestion/archive.py`, `ingestion/bronze.py` | Retries 2/4/8 s and 404 → missing are kept. JSON-lines validation is new (reject an archive below 99% valid lines). Success only after upload + HEAD verify. |
| `ingestion/manifest.py` (SQLite) | `metadata/store.py` + `migrations/d1/0001_initial.sql` | Same statuses (processing, success, missing, failed). Guarded state transitions, stale `processing` recovery and a lease lock are new. |
| `ingestion/backfill.py` | `ingestion/backfill.py`, `ingestion/schedule.py` | End-exclusive, aligned hours; `max_archives` bound; scheduled selection of new, failed and missing hours. |
| `transformations/flatten.py`, `schemas.py` | `silver/parse.py`, `silver/schema.py` | Same canonical columns plus `archive_hour` and `source_line` (ADR-009). |
| `transformations/quality.py` | `silver/quality.py` | The same 7 first-match rejection reasons. Dedup is now deterministic. |
| `transformations/silver.py`, `incremental_writer.py`, `partition_planner.py`, `transformation_manifest.py` | `silver/builder.py`, `silver/planner.py` | Planner ported as is. Modified and removed archives are now handled (legacy only printed "Full rebuild required"). Cross-partition duplicates expand the affected dates. |
| Spark session (`spark_session.py`) | `silver/duck.py` | Session timezone UTC in both. |
| `loading/*`, `sql/clickhouse/**` | removed | Gold reads Silver Parquet directly. |
| `dbt/` (dbt-clickhouse) | `dbt/` (dbt-duckdb) | Marts recompute affected dates on top of persisted state. 26 singular tests ported (some re-scoped, plan C11) plus new tests; 242 dbt nodes pass on real data. |
| `scripts/plan_gold_refresh.py` | `gold/planner.py`, `gold/runner.py`, `gold/fingerprint.py` | Strategies `full_rebuild`, `incremental` (was `incremental_candidate`), `coverage_only` and `no_refresh`. |
| `scripts/run_dbt.py` | `gold/dbt_runner.py` | Parses `run_results.json`. |
| `gold_checkpoint.json` | `gold/snapshots/<version>/manifest.json`, `gold/current.json`, D1 `gold_publications` | ADR-005. |
| `coverage/weekly.py`, `coverage/verified.py` | same paths, rewritten | The "loaded" stage now means "current Silver partition consumed by the published Gold build" (plan C12). |
| `coverage/publisher.py`, `sync.py`, `fingerprint.py` | removed; the pure fingerprint function moved to `gold/fingerprint.py` | |
| Metabase dashboards and grants | `worker/` + `web/` | 7 dashboards plus repository detail, behind Access. |
| `compose.yaml` | removed | Local development uses `wrangler dev --local` and the filesystem store. |
| `main.py` | removed | `gei` CLI (`cli.py`). |
| `scripts/benchmark_analytics.py` | `gei benchmark` (`ops/benchmark.py`) | |
| `scripts/generate_test_silver.py`, `inspect_bronze.py`, `verify_archive_coverage.py`, `verify_dbt_access.py` | `fixtures.py`, `gei verify-equivalence`, tests | |
| Spark- and ClickHouse-based tests | DuckDB, storage and metadata tests | Every behavior test has an equivalent (see tests/). |

## Silver equivalence evidence

The DuckDB Silver layer was compared with the legacy PySpark output on the same 25 GH
Archive hours. Full method and numbers:
[benchmark-results.md#silver-equivalence](benchmark-results.md#silver-equivalence).

| Check | Result |
|---|---|
| Rows 2026-11-01 / 2026-11-02 / total | 48,932 / 68,817 / 117,749 in both |
| event_id missing / extra | 0 / 0 |
| Column values (25 legacy columns, joined on event_id) | 0 mismatches in every column |
| Quarantine | 1 row (`missing_repo_id`) in both |
| Legacy `gold_checkpoint.json` partition counts | equal to the new per-date Silver counts |

Gold was then built on the same data: dbt reported 242 passed and 0 failed.

## Known legacy gaps fixed (not ported)

- **Dedup tie-break:** `dropDuplicates` without a tie-break became deterministic ordering by
  `(archive_hour, source_line)`, with losers stored (ADR-009).
- **Modified and removed archives:** these are now reprocessed incrementally instead of
  printing "Full rebuild required".
- **PR merge detection:** verified against real Bronze. Current payloads carry only
  `pull_request.id` and `number`, so `action = 'merged'` is the only merge signal. The
  legacy definition is kept (docs/data-quality.md).

## Cut-over steps

1. Create the Cloudflare resources and GitHub secrets (docs/deployment.md, steps 1-8).
2. Deploy the Worker (`deploy.yml`).
3. Dispatch `pipeline.yml` in `backfill` mode for the history you want, at most 168 hours
   per run, then let the schedule take over.
4. Decommission the legacy stack. There is nothing to migrate: ClickHouse and Metabase held
   only data derived from GH Archive.

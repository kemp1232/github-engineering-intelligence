# Benchmark results

Everything in the "Measured" tables was measured on the machine described below. Anything
derived from those numbers (monthly minutes, steady-state storage, operations) is labelled
**estimate** and shows its formula. Nothing here was measured on Cloudflare or on a GitHub
runner, because nothing has been deployed yet.

Sections:
- [Pipeline benchmark (`gei benchmark`)](#pipeline-benchmark-gei-benchmark): ingest, Silver,
  Gold full rebuild, no-op rerun, peak RSS, sizes per layer, dashboard payloads.
- [Monthly estimates](#monthly-estimates): GitHub Actions minutes, R2 storage and operations,
  D1 rows written.
- [Silver equivalence](#silver-equivalence): DuckDB Silver versus the legacy PySpark Silver.

## Pipeline benchmark (`gei benchmark`)

### Method

```bash
uv run gei benchmark --bronze-dir <legacy>/data/bronze --out result.json   # or: make benchmark
```

`gei benchmark` (src/github_engineering_intelligence/ops/benchmark.py) creates a fresh local
object store and SQLite metadata database in a new work directory, then runs each stage as
its own `gei` child process:

| Stage | Command |
|---|---|
| bronze_ingest | `gei ingest-dir --source <dir>`: copy, gzip + JSON-lines validation, sha256, store, HEAD verify |
| silver_build | `gei silver run`: initial build of every date |
| gold_full_rebuild | `gei gold run --force-full`: inputs, dbt build with all tests, export, validation, publish |
| noop_rerun | `gei pipeline run --mode backfill --source <dir>` over the same files; must end `no_op` |

- Wall time is measured around each child process with `ops.benchmark.measure()`, so it
  includes Python start-up, like a real CLI invocation.
- Peak RSS comes from `os.wait4()` for that child. It covers the child and the processes it
  waited for, including the `dbt` subprocess.
- Sizes per layer are listed from the object store after every stage.
- The input directory is only read. The work directory is removed afterwards unless `--keep`
  is passed.
- `tests/integration/test_benchmark_cli.py` runs the same command on a 6-hour synthetic fixture.

### Environment

- Linux 7.0.0-44-generic x86_64, 12 logical CPUs
- Python 3.12.3, DuckDB 2.0.1, dbt-duckdb 1.11.1
- DuckDB defaults `memory_limit=4GB`, `threads=2`
- Local filesystem object store (`LocalObjectStore`) with SQLite metadata. No network: GH
  Archive download time and R2/D1 latency are **not** included.

### Measured: 25 real GH Archive hours

Input: the 25 local archives (2026-11-01 hours 0-9 and 2026-11-02 hours 0-14),
140,989,664 bytes, 117,750 lines.

| Stage | Wall time | Peak RSS | Result |
|---|---:|---:|---|
| bronze_ingest | 6.77 s | 55 MB | 25 archives stored |
| silver_build | 13.97 s | 868 MB | 2 partitions + 1 quarantine object |
| gold_full_rebuild | 17.80 s | 451 MB | `full_rebuild`, dbt 242 nodes passed (0 failed), published |
| **ingest + Silver + Gold** | **38.54 s** | | |
| noop_rerun (full pipeline) | 0.29 s | 51 MB | `no_op`: 25 archives skipped, no Silver change, Gold `no_refresh` |

Gold stage breakdown (from the run's own timings): dbt build 15.19 s, export 1.08 s,
input preparation 0.61 s, upload + validation + pointer 0.59 s.

| Layer after the Gold stage | Objects | Bytes |
|---|---:|---:|
| bronze | 25 | 140,989,664 |
| silver | 3 | 5,132,408 |
| gold (state, marts, dashboards, 64 repo shards, manifest, pointer) | 83 | 18,500,715 |
| total | 111 | 164,622,787 |

The no-op rerun wrote no objects: the layer sizes were identical after it.

Rows inserted into the metadata database (SQLite here, D1 in production; updates are not
counted): ingest 26, Silver 80, Gold 4, no-op rerun 1 (its `pipeline_runs` row).

### Measured: Gold payload sizes

| Dataset | Bytes |
|---|---:|
| overview | 3,381 |
| contributors | 13,239 |
| pull_requests_issues | 3,241 |
| technology | 11,200 |
| repository_health | 98,559 |
| training | 131,502 |
| pipeline | 1,690 |
| repositories (index, top 5,000) | 892,460 |
| repo shards (64 objects) | 5,099,256 total, 101,593 largest |
| mart_contributor_weekly (Parquet) | 1,655,486 |
| mart_pr_lifecycle (Parquet) | 1,592,845 |
| mart_contributor_retention (Parquet) | 709,709 |
| mart_issue_lifecycle (Parquet) | 610,479 |
| mart_weekly_coverage (Parquet) | 2,061 |

| Gold state (Parquet, per month) | Bytes |
|---|---:|
| contributor_daily | 3,061,898 |
| lifecycle_events | 2,482,262 |
| repository_daily | 2,100,884 |
| event_type_daily | 1,384 |

Every dashboard payload is below `dashboard.max_payload_bytes` (2,000,000) in
config/budgets.yml. The largest object a dashboard request downloads is the repository
index, at 892 KB.

### Measured: incremental Gold on the synthetic fixture

`make pipeline-local` runs the pipeline over 372 synthetic hours in three backfill windows:

| Run | Archives | Gold strategy | Affected dates | Gold total | of which dbt |
|---|---:|---|---:|---:|---:|
| 1 | 168 | full_rebuild | 7 | 12.03 s | 11.29 s |
| 2 | 168 | incremental | 7 | 12.72 s | 11.85 s |
| 3 | 36 | incremental | 2 | 12.85 s | 12.01 s |

On small inputs, Gold time is dominated by dbt's fixed per-run cost (parsing and running
about 240 models and tests), not by data volume. An incremental run is therefore not faster
than a full rebuild at this size. Its benefit is that it reads only the affected Silver
partitions plus the persisted state, so its cost does not grow with history.

## Monthly estimates

These are **estimates**, derived from the measured numbers above and the settings in
config/budgets.yml. `gei benchmark` writes them under `estimates` in its JSON result.

| Quantity | Estimate | Formula | Free allowance |
|---|---:|---|---|
| GitHub Actions minutes, build bound | 77.1 min/month | 120 scheduled runs x 38.54 s / 60 | Public repository: standard runners are free |
| GitHub Actions minutes, no-op bound | 0.6 min/month | 120 x 0.29 s / 60 | same |
| R2 storage, steady state | 2.19 GB | bronze 5.64 MB/archive x 24 x 14 days (1.89 GB) + Silver 205 KB/archive x 24 x 45 days (0.22 GB) + Gold 18.5 MB x (1 + 3 previous manifests) (0.07 GB) | 10 GB (warn 8 GB, hard stop 9.5 GB) |
| R2 Class A operations | 13,920/month | 120 x estimate_operations(12 archives, 2 partitions, 83 Gold objects).class_a | 1,000,000/month |
| R2 Class B operations (pipeline only) | 13,680/month | 120 x estimate_operations(...).class_b | 10,000,000/month |
| D1 rows written per scheduled run | 72 | 4 x 12 archives + 2 x 2 partitions + 20 | budget 50,000/day (config) |

Caveats:
- The build bound is conservative: it rebuilds all 25 archives in one run, while a
  scheduled run ingests at most 12 (`max_archives_scheduled`).
- Minutes exclude runner setup (checkout, `uv sync`) and GH Archive downloads, which were
  not measured. Add them once the first real runs report their duration.
- Storage assumes every hour is as large as the 25 local archives (about 4,700 events per
  hour). It scales linearly with archive size: at this rate the 9.5 GB hard stop would be
  reached at about 24 MB per archive on average (9.5 / 2.19 x 5.64 MB). The budget check
  stops uploads before that happens (docs/cost-management.md).
- Class B for the dashboard depends on traffic. Each uncached API request reads
  `gold/current.json` plus one object; the manifest is cached in the Worker isolate.

## Silver equivalence

The DuckDB Silver layer was checked against the legacy PySpark Silver output (commit
70c251c) on the same 25 local GH Archive hours: 2026-11-01 hours 0-9 and 2026-11-02
hours 0-14.

### Method

```bash
uv run gei db migrate
uv run gei ingest-dir --source <legacy>/data/bronze      # 25 archives -> local store
uv run gei silver run
uv run gei verify-equivalence --legacy-silver <legacy>/data/silver/events
GEI_LEGACY_DATA_DIR=<legacy>/data uv run pytest -q -m realdata   # same check as a test
```

- The recorded run used the `github-engineering-intelligence` console script. It runs the
  same `cli:main` as `gei`; the `gei` entry point is only installed after the next `uv sync`.
- `verify-equivalence` compares the current Silver partitions with the legacy Parquet
  dataset. It checks row counts per `event_date`, the event_id sets in both directions,
  and every legacy canonical column on rows joined by `event_id`.
- Legacy normalisation (plan C3):
  - `source_file` is compared on its basename, because legacy stores an absolute
    `file://` URI.
  - `event_date` is compared as text, because legacy uses a hive partition string.
  - Timestamps are compared at microsecond precision in UTC.

### Results

| Metric | DuckDB Silver | Legacy PySpark | Match |
|---|---:|---:|---|
| Rows 2026-11-01 | 48,932 | 48,932 | yes |
| Rows 2026-11-02 | 68,817 | 68,817 | yes |
| Rows total | 117,749 | 117,749 | yes |
| event_id missing in new / extra in new | 0 / 0 | - | yes |
| Columns compared (all legacy columns except the join key) | 25 | 25 | 0 mismatching values in every column |
| Quarantined rows | 1 (`missing_repo_id`) | 1 (`missing_repo_id`) | yes |

The DuckDB run reported these counts:

| Raw lines | Valid | Quarantined | Duplicates | Clean |
|---:|---:|---:|---:|---:|
| 117,750 | 117,749 | 1 | 0 | 117,749 |

Reconciliation holds: raw = clean + invalid + duplicate (117,750 = 117,749 + 1 + 0). The
legacy deduplication had no deterministic tie-break, but these 25 archives contain no
duplicate event_ids, so that difference could not change the result here. The new
deterministic tie-break is covered by `tests/test_silver_dedup.py`.

The per-date row counts also equal the legacy `gold_checkpoint.json` partition row counts
(2026-11-01 = 48,932; 2026-11-02 = 68,817).

### Local runtime (same run)

| Step | Wall time | Peak RSS |
|---|---:|---:|
| `ingest-dir` (25 archives: copy, gzip and JSON-lines validation, sha256, store, HEAD verify) | 6.7 s | 55 MB |
| `silver run` (initial build of both dates) | 13.6 s | 704 MB |
| `silver run` again with no changes (no-op) | 0.24 s | - |

| Layer | Objects | Bytes |
|---|---:|---:|
| Bronze (25 gzip archives) | 25 | 140,989,664 |
| Silver (2 partitions + 1 quarantine object; ZSTD Parquet) | 3 | 5,132,408 |

Environment:
- Linux 7.0.0-44-generic, 12 logical CPUs
- Python 3.12.3, DuckDB 2.0.1, defaults `memory_limit=4GB` and `threads=2`
- Local filesystem object store with SQLite metadata
- Times come from `/usr/bin/time -v` around `uv run`, so they include interpreter startup.

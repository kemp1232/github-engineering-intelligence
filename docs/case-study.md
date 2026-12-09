# Case study: a $0/month engineering intelligence platform

## Problem

GitHub's public event stream (GH Archive, one gzip file per hour) can answer useful
engineering questions:

- Which repositories are healthy?
- Are contributors coming back?
- How long do pull requests take to merge?
- Which technologies are gaining momentum and are worth training people on?

The first version answered them with a laptop-scale stack: PySpark, ClickHouse,
dbt-clickhouse and Metabase in Docker Compose. It was:

- **expensive to keep running** (a JVM, a warehouse and a BI server);
- **impossible to schedule cheaply**;
- **fragile in subtle ways:**
  - deduplication without a tie-break;
  - modified archives that only printed "Full rebuild required";
  - checkpoints that could disagree with what users saw.

## Constraints

- **$0/month:** free tiers only. The repository is public, so GitHub Actions standard
  runners are free.
- **Private dashboards:** behind Cloudflare Access.
- **Correctness first:** no mixed snapshots, deterministic results, an incremental build
  equal to a full rebuild, and missing data never shown as zero.
- **Cost guardrails** that stop safely before a free tier is exceeded.

## Decisions

The full list is in [architecture-decisions.md](architecture-decisions.md).

1. **DuckDB + dbt-duckdb on GitHub Actions** instead of Spark + ClickHouse + Airflow. Each
   run fits one runner: 12 archives on a schedule, 168 in a backfill.
2. **R2 for objects, D1 for metadata.** The same SQL migrations run on SQLite locally.
3. **Immutable, content-addressed Gold snapshots** with a manifest and a single
   compare-and-swap pointer. Readers never see a mix of snapshots, and rollback means
   repointing the pointer.
4. **Persisted Gold state** (daily marts and a compact lifecycle extract, per month).
   Incremental runs only read the affected Silver dates.
5. **One Worker for the API and the SPA** (Static Assets). Cloudflare Access does not
   protect production `*.pages.dev`; the Worker verifies the Access JWT as well and fails
   closed.
6. **Coverage-aware metrics.** A week is complete only with 168 verified hours. Retention,
   growth, health and training scores are `null` with a reason otherwise.
7. **Transparent, config-driven scoring.** Training ranks technologies and repositories by
   momentum, with evidence and an explicit caveat.

## Results (measured locally; nothing deployed yet)

From [benchmark-results.md](benchmark-results.md), on 25 real GH Archive hours (141 MB,
117,750 events):

| Step | Time | Peak RSS |
|---|---:|---:|
| Bronze ingest | 6.8 s | 55 MB |
| Silver build | 14.0 s | 868 MB |
| Gold full rebuild (242 dbt nodes, publish) | 17.8 s | 451 MB |
| No-op rerun of the whole pipeline | 0.29 s | 51 MB |

- **Equivalence:** the DuckDB Silver matches the legacy PySpark Silver exactly. Row counts,
  event_id sets and all 25 compared columns are identical, with the same single quarantined
  row.
- **Storage:** 141 MB Bronze becomes 5.1 MB Silver Parquet and an 18.5 MB Gold snapshot.
  Every dashboard payload is at most 892 KB.
- **Estimated cost:**
  - about 77 GitHub Actions minutes a month (free for public repositories);
  - about 2.2 GB of R2 storage at steady state, against 10 GB free;
  - about 14k R2 Class A operations a month, against 1M free.

  All three are estimates with stated formulas.
- **Tests:**
  - Python unit and integration tests, including incremental-equals-full and failure
    injection at every publication boundary;
  - Worker vitest suites;
  - web component tests and Playwright end-to-end tests against `wrangler dev`.

## What remains

- Deployment is prepared but not executed: Cloudflare resources, the R2 subscription
  checkout and GitHub secrets (docs/deployment.md).
- R2 conditional PUT, D1 batch atomicity and the real Access JWKS are verified only against
  stubs. A first-deploy verification step is documented.
- Runtime on GitHub runners, including downloads, has to be measured on the first real runs.

## Lessons

- Verify source data before porting semantics. Current GH Archive payloads carry no PR
  `merged` flag, so `action = 'merged'` is the only merge signal, and PushEvent does not
  appear at all.
- On small inputs, dbt's fixed per-run cost (about 12 s) dominates Gold. Incremental
  builds pay off in bounded I/O as history grows, not in speed today.
- Make "nothing changed" a first-class outcome. A no-op run costs 0.29 s and writes no
  objects.

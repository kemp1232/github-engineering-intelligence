# Architecture

GEI has three runtime parts:

- a batch pipeline (Python, DuckDB, dbt-duckdb) that runs in GitHub Actions;
- object storage (R2) and a metadata database (D1);
- one Cloudflare Worker that serves the API and the dashboards.

The reasons for each choice are in [architecture-decisions.md](architecture-decisions.md).

```mermaid
flowchart TB
  subgraph GH[GitHub Actions]
    CI[ci.yml<br/>PR + push]
    PIPE[pipeline.yml<br/>cron 17 */6 * * * + dispatch]
    DEP[deploy.yml<br/>after CI on main]
  end
  subgraph CF[Cloudflare]
    R2[(R2 bucket gei-data<br/>bronze/ silver/ gold/)]
    D1[(D1 gei-metadata)]
    W[Worker gei<br/>/api/* + Static Assets]
    ACC[Access application]
  end
  GHA[GH Archive] --> PIPE
  PIPE -->|S3 API, conditional PUT| R2
  PIPE -->|D1 HTTP API, batched SQL| D1
  DEP -->|wrangler d1 migrations apply| D1
  DEP -->|wrangler deploy| W
  ACC --> W
  W -->|binding GOLD, reads gold/ only| R2
  W -->|binding DB, SELECT only| D1
  User[Browser] --> ACC
```

## Pipeline run

`gei pipeline run` (src/github_engineering_intelligence/pipeline.py) runs these steps under
a lease lock in D1 (`pipeline_lock`). GitHub Actions also serializes runs with the
concurrency group `gei-pipeline`.

```mermaid
sequenceDiagram
  participant A as Actions job
  participant D as D1
  participant R as R2
  A->>D: acquire lock (lease), start pipeline_runs row
  A->>D: recover stale "processing" archives
  A->>R: list prefixes (storage budget)
  loop each selected hour (<= 12 scheduled, <= 168 backfill)
    A->>D: begin_archive (processing, attempt+1)
    A->>A: download, validate gzip + JSON lines, sha256
    A->>R: PUT bronze object, HEAD verify size + sha256
    A->>D: complete_archive_success
  end
  A->>R: GET affected Silver inputs
  A->>R: PUT new Silver partitions (immutable, content-addressed)
  A->>D: commit_silver (one batch)
  A->>R: GET pointer + manifest + state
  A->>A: dbt build (all tests) on a temporary DuckDB, export datasets
  A->>R: PUT Gold objects + manifest (if absent)
  A->>R: HEAD every object (validation)
  A->>R: PUT gold/current.json If-Match previous ETag (CAS)
  A->>D: publish (supersede previous, coverage, folded partitions)
  A->>D: finish run, release lock
```

### Bronze

- One object per GH Archive hour:
  `bronze/year=YYYY/month=MM/day=DD/hour=HH/events.json.gz`, with sha256 metadata.
- An hour is marked `success` only after the upload and a HEAD check of size and hash.
- Re-ingesting identical content is a no-op (`unchanged`). Changed content is re-uploaded,
  and the Silver build treats that hour as a modified archive.
- Each download tries 4 times (backoff 2, 4 and 8 s) on 429, 5xx and connection errors.
- A 404 is recorded as `missing`, and scheduled runs retry it for 24 h. A `failed` hour is
  selected again by later scheduled runs, up to 6 attempts in total.

### Silver

- One immutable Parquet object per event date:
  `silver/events/event_date=YYYY-MM-DD/<sha256>.parquet`. D1 `silver_partitions` points to
  the current version.
- Dedup losers are stored in `silver/duplicates/`, and quarantined rows per archive in
  `silver/quarantine/`.
- Incremental rule: for each affected date, take the stored winners and losers, drop the
  rows of reprocessed or removed archives, add the new rows, then deduplicate again by
  `(archive_hour, source_line)`. The result equals a full rebuild, which is tested in
  `tests/test_silver_incremental.py`.
- Cross-partition duplicates are checked against neighbouring dates (±1 day), which are
  then rebuilt too.

### Gold

- dbt-duckdb runs on a temporary DuckDB file per run. Python prepares the `inputs` schema:
  the Silver rows of the affected dates, the affected dates themselves, persisted state,
  coverage weeks and technology rules.
- Persisted state (Parquet per month): `repository_daily`, `contributor_daily`,
  `lifecycle_events` and `event_type_daily`. Daily marts recompute the affected dates and
  keep state rows for every other date. Lifecycle marts are rebuilt from the compact
  lifecycle extract (365-day lookback).
- Strategies: `full_rebuild` (no previous snapshot, or a changed model fingerprint or state
  schema), `incremental`, `coverage_only` and `no_refresh`. Every strategy runs the same SQL.
- dbt runs all schema tests plus the singular tests in dbt/tests. Any failure aborts the run
  before anything is published.

### Publication

1. Objects (`gold/objects/<dataset>/<sha256>.<ext>`) and the manifest
   (`gold/snapshots/<version_id>/manifest.json`) are written with put-if-absent.
2. The snapshot is validated: every object is HEADed for size and hash, row counts and
   payload bounds are checked, and the dbt result must be clean.
3. `gold/current.json` is replaced with `If-Match: <previous ETag>` (or
   `If-None-Match: *` on the first publication). A concurrent publisher loses the CAS and
   its run fails without side effects.
4. D1 is updated last. If the run dies between steps 3 and 4, the next run reconciles D1
   from the pointer.

If the computed content digest equals the current manifest's digest, the run publishes
nothing (`noop`). Failure injection points (`GEI_FAIL_AT`) prove each boundary in
`tests/integration/test_gold_publication.py`.

## Serving

```mermaid
flowchart LR
  B[Browser] -->|Access login, CF_Authorization cookie| E[Cloudflare edge]
  E -->|"/assets/*, /, SPA routes<br/>(Static Assets, no Worker invocation)"| SA[web/dist]
  E -->|"/api/* (run_worker_first)"| W[Worker]
  W -->|verify Cf-Access-Jwt-Assertion<br/>JWKS, iss, aud, exp| W
  W -->|current.json -> manifest -> object| R2[(R2 GOLD binding)]
  W -->|SELECT pipeline_runs| D1[(D1 DB binding)]
```

- **Routes:** `GET /api/health`, `/api/manifest`, `/api/datasets/:name` (allow-list of the 7
  dashboards), `/api/repositories?q=&limit=&cursor=`, `/api/repositories/:id` and
  `/api/pipeline/runs?limit=`.
- **Auth:** the Access JWT is checked before anything else. A missing token returns 401, and
  an invalid, expired, wrong-audience or wrong-issuer token returns 403. While the Access
  settings are empty, production fails closed. The check is skipped only when
  `ENVIRONMENT=development` and the Access settings are empty.
- **Snapshot reads:** the Worker follows only `gold/current.json` to the manifest
  (sha256-checked) to objects listed in it. Keys must match
  `^gold/objects/<dataset>/<sha256>.(json|parquet)$`. A size or envelope mismatch returns
  503 rather than mixing snapshots.
- **Caching:** the ETag is derived from the snapshot version, and `If-None-Match` returns 304.
- **Headers:** `nosniff`, `no-referrer`, `DENY`, and a CSP of `default-src 'none'` on API
  responses. Static assets get their headers from `web/public/_headers`.
- **Dashboards:** the SPA (React 19, Vite, TanStack Query, Recharts, Tailwind) fetches only
  same-origin `/api`. The date range lives in the URL, and missing periods are never drawn
  as zero.

## Metadata (D1)

The schema is in migrations/d1/0001_initial.sql. Wrangler applies it to D1 (`deploy.yml`),
and the Python runner applies the same file to SQLite locally.

| Table | Purpose |
|---|---|
| archives | One row per GH Archive hour. Status: processing, success, missing or failed. Also hash, size, attempts, event dates. |
| archive_transformations | Silver processing of each archive: hash, silver version, counts. |
| silver_partitions | Current Silver object per event date, its version and the Gold version that folded it. |
| gold_publications | Snapshot versions: staged, validated, published, failed or superseded. |
| pipeline_runs | Run history, shown on the Pipeline dashboard. |
| pipeline_lock | Lease lock (owner, expires_at). |
| data_quality_results, storage_usage, coverage_weeks | Quality results, storage snapshots, weekly coverage. |

## Configuration

| File | Content |
|---|---|
| config/budgets.yml | R2 warn/hard limits, archives per run, runtime, D1 rows/day, retention, dashboard bounds |
| config/analytics.yml | Health and training windows, thresholds, weights, lifecycle lookback |
| config/technology_rules.yml | Ordered regex rules mapping repositories to technology categories |
| .env.example | Runtime environment variables (placeholders only) |
| worker/wrangler.jsonc | Worker bindings and vars, including the D1 id and the Access team domain and AUD |

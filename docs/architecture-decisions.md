# Architecture decisions

Each record states the context, the decision, the alternatives considered and the
consequences. Status is "accepted" for all of them unless noted.

## ADR-001: DuckDB instead of Spark for Silver and Gold

- **Context:**
  - Each run handles at most 168 hourly archives, and usually 12.
  - The 25 local archives (141 MB compressed, 117,750 events) build Silver in 14 s with a
    868 MB peak RSS (docs/benchmark-results.md).
  - The legacy PySpark stack needed a JVM, a Spark session and a separate warehouse
    (ClickHouse).
- **Decision:**
  - DuckDB in-process reads GH Archive JSON lines with explicit column types and writes
    ZSTD Parquet.
  - dbt-duckdb builds Gold on a temporary DuckDB file for each run.
  - Resource limits are configurable (`memory_limit` 4 GB, 2 threads, spill to
    `temp_directory`).
- **Alternatives:**
  - PySpark on Actions: JVM start-up and memory overhead for small batches.
  - A hosted warehouse: costs money or has free-tier limits that do not fit hourly batches.
- **Consequences:**
  - A standard GitHub runner is enough, and there is no cluster or service to run.
  - Silver equivalence with the legacy PySpark output was verified on all 25 archives:
    identical row counts, event_id sets and all 25 compared columns.
  - Single-node scale is the limit. The budgets in config/budgets.yml bound each run.

## ADR-002: R2 for objects, D1 for metadata

- **Context:** the pipeline needs durable object storage for Bronze, Silver and Gold, plus
  small transactional metadata: archive status, partition versions, publications, runs and
  the lock.
- **Decision:**
  - R2 is reached through its S3 API (boto3) from the pipeline, and through a private
    binding from the Worker.
  - D1 holds the metadata. The pipeline calls its HTTP API with batched, parameterized
    statements. The Worker reads it through a binding.
  - The same migration files serve D1 (wrangler) and local SQLite (the Python runner).
- **Alternatives:**
  - S3: egress and storage are not free.
  - Postgres-as-a-service: another vendor and another credential.
  - Metadata as JSON objects in R2: no transactions or constraints.
- **Consequences:**
  - Writes go to R2 first and D1 second. Orphan objects are harmless and are removed by
    retention.
  - R2's conditional PUT and D1's batch atomicity have been verified only against stubs so
    far. The first deployment includes a verification step
    (docs/operations-runbook.md#first-deploy-verification).

## ADR-003: Worker with Static Assets instead of Cloudflare Pages

- **Context:**
  - The dashboards must be private.
  - Cloudflare's documented Pages known issue: Access can protect Pages preview deployments
    but not the production `*.pages.dev` hostname. A Pages project would therefore serve
    the SPA publicly unless a custom domain is added.
- **Decision:**
  - One Worker (`gei`) serves both the API and the built SPA through Workers Static Assets.
  - `assets.run_worker_first: ["/api/*"]`: only API requests run Worker code. Asset
    requests are served directly and do not count as Worker invocations.
  - One Access self-hosted application on the Worker's workers.dev hostname protects both.
  - `preview_urls: false`, so no unprotected preview hostname exists.
- **Alternatives:**
  - Pages plus a Worker API: two origins, CORS, and an unprotected production hostname.
  - Pages with a custom domain: requires owning a zone.
- **Consequences:**
  - Same-origin API with no CORS, and one deployment unit.
  - Assets rely on Access at the edge. They contain no data: the bundle has no fixtures,
    and the data comes only from `/api`.

## ADR-004: Verify the Access JWT in the Worker

- **Context:** Access at the edge is the first gate. If the Access application is
  misconfigured or removed, the Worker would otherwise serve data to anyone.
- **Decision:**
  - Every `/api/*` request must carry `Cf-Access-Jwt-Assertion`.
  - The Worker verifies the token with `jose`:
    - keys from the team JWKS, `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`;
    - RS256 only;
    - `iss` equal to the team domain and `aud` equal to the application's AUD tag;
    - `exp` and `iat` required, with 30 s clock tolerance.
  - A missing token returns 401. Any invalid token returns 403. While the team domain or AUD
    is unset, production fails closed (500 `auth_not_configured`).
- **Alternatives:** trust the edge alone, or check only that the header is present. Neither
  protects against misconfiguration.
- **Consequences:**
  - Defense in depth, at the cost of one JWKS fetch per isolate (cached).
  - Local development skips the check only when `ENVIRONMENT=development` and the Access
    settings are empty.
  - The real JWKS endpoint has not been exercised yet; the tests use a local key pair.

## ADR-005: Versioned manifest plus a compare-and-swap pointer

- **Context:** dashboards must never show a mix of two Gold builds, and a crash mid-publish
  must not corrupt what readers see.
- **Decision:**
  - Gold objects are content-addressed and immutable (`gold/objects/<dataset>/<sha256>`).
  - Each build writes a manifest (`gold/snapshots/<version_id>/manifest.json`) that lists
    every object with its size, sha256, row count and schema.
  - `gold/current.json` is the only mutable key. It is replaced with
    `If-Match: <previous ETag>`, or `If-None-Match: *` for the first publication.
  - D1 records the publication after the pointer moves. The next run reconciles D1 if the
    process died in between.
- **Alternatives:**
  - Overwriting fixed keys: readers can see a mix of old and new objects.
  - D1 as the pointer: the Worker would need two systems to agree on every read.
- **Consequences:**
  - Readers follow pointer, then manifest, then objects. A losing concurrent publisher fails
    cleanly.
  - Rollback means repointing `current.json` to an older manifest.
  - Failure injection tests cover the boundaries after upload, before the pointer and after
    the pointer.

## ADR-006: No DuckDB-Wasm in the browser

- **Context:** the dashboards could query Parquet in the browser with DuckDB-Wasm.
- **Decision:**
  - Not used. The pipeline precomputes compact JSON per dashboard, bounded by
    `dashboard.max_payload_bytes` (2 MB). The largest measured payload is 892 KB, the
    repository index.
  - Repository detail comes from 64 pre-sharded objects.
- **Alternatives:** DuckDB-Wasm over the Gold Parquet marts.
- **Consequences:**
  - Avoids several MB of Wasm and a `wasm-unsafe-eval` CSP exception.
  - Slow first loads are avoided, and the CSP stays `script-src 'self'`.
  - Ad-hoc browser queries are out of scope. Analysts can read the Parquet marts listed in
    the manifest.

## ADR-007: GitHub Actions instead of Airflow

- **Context:** one pipeline, four runs a day, a public repository.
- **Decision:**
  - `pipeline.yml` runs on cron `17 */6 * * *` and on `workflow_dispatch` (backfill and
    repair inputs).
  - The concurrency group `gei-pipeline` is never cancelled, and the job timeout is
    75 minutes.
  - The D1 lease lock prevents overlaps even outside Actions.
- **Alternatives:** Airflow or Dagster, which need an always-on scheduler, a database and
  workers.
- **Consequences:**
  - Standard runners are free for public repositories, and there is no infrastructure to
    operate.
  - Scheduled workflows can start late under load, and GitHub disables them in repositories
    without activity for 60 days. The runbook covers re-enabling them.
  - No DAG UI. The Pipeline dashboard and the step summary show run history.

## ADR-008: Momentum-based training scoring (Q2 override)

- **Context:** the training dashboard was first planned as a "learning example" ranking
  based on review intensity and merge ratio. The product owner overrode this: training
  should point to technologies and repositories worth upskilling in now.
- **Decision:**
  - Rank technology categories (from config/technology_rules.yml) and repositories by
    momentum evidence over complete weeks:
    - qualifying-contributor growth;
    - qualifying-contribution growth;
    - star and fork trends;
    - PR activity growth;
    - activity consistency;
    - sustained momentum.
  - Weights, thresholds and the growth cap live in config/analytics.yml `training`.
  - A candidate gets a score only with at least 2 complete weeks, 3 qualifying contributors
    and 20 qualifying contributions. Otherwise its status is `insufficient_evidence` and its
    score is `null`.
  - Every candidate carries its evidence, supporting weeks, coverage, eligibility and a
    caveat that business relevance must be assessed separately.
- **Alternatives:** the original learning-example ranking, or an opaque ML model.
- **Consequences:**
  - The scores are transparent and reproducible.
  - With incomplete coverage the dashboard shows "insufficient evidence" rather than a
    misleading ranking. The 25-hour real-data snapshot has 0 complete weeks, so every real
    candidate is `insufficient_evidence` until the pipeline has run for two full weeks.

## ADR-009: Deterministic deduplication with stored losers

- **Context:** the legacy `dropDuplicates` had no tie-break. Incremental dedup that keeps
  only winners differs from a full rebuild when an archive is removed (plan C8).
- **Decision:**
  - Keep `row_number() = 1` over `event_id`, ordered by `(archive_hour, source_line)`.
  - Store losers per date in `silver/duplicates/`.
  - Add the columns `archive_hour` and `source_line` to Silver.
- **Consequences:** incremental equals full rebuild, including for removed archives. Silver
  has two more columns than the legacy schema.

## ADR-010: Budgets, retention and fail-safe stops in one config file

- **Decision:** every limit lives in config/budgets.yml:
  - R2 warn at 8 GB and hard stop at 9.5 GB of the 10 GB free tier;
  - 12 archives per scheduled run and 168 per backfill;
  - 60-minute runtime with 15 minutes reserved for Gold;
  - D1 rows written per day;
  - retention of 14 days for Bronze and 45 days for Silver, with 3 previous manifests kept.

  Uploads are checked before they happen. Retention is a dry run unless explicitly applied.
- **Consequences:**
  - The pipeline stops (exit code 3, run status `stopped_budget`) before exceeding the
    budget.
  - Retention never deletes:
    - objects referenced by the current manifest or the 3 previous ones;
    - Silver that has not been folded into published Gold state;
    - `gold/current.json`.

## ADR-011: D1 binding is read-write; the Worker only issues parameterized SELECTs

- **Context:** D1 bindings cannot be made read-only.
- **Decision:** the Worker's only D1 query is a parameterized `SELECT` on `pipeline_runs`
  with a bounded `LIMIT`. All writes come from the pipeline through the HTTP API token.
- **Consequences:** a Worker compromise could in principle write to D1. This is accepted for
  the free tier and documented here.

## ADR-012: Fingerprint changes after Silver retention (known limitation)

- **Context:** Silver is kept for 45 days. After a model change, a full rebuild cannot
  recompute older dates.
- **Decision:**
  - Older dates keep the state rows built under the previous model.
  - The manifest records `state_mixed_fingerprint_dates`.
  - A state schema change on dates without Silver fails closed
    (`state_upgrade_requires_backfill`).
- **Consequences:** historical rows can lag a model change. Recomputing them requires a
  Bronze re-ingest (backfill) of those hours.

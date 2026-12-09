# Local development

Local work needs no cloud account, Docker or Java:

- Python uses a filesystem object store under `.local/` and SQLite metadata.
- The Worker runs under `wrangler dev --local`, with local R2 and D1 in `.wrangler/`.

## Prerequisites

- uv (it installs Python 3.12 from `.python-version`)
- Node >= 22 and pnpm 11 (`packageManager` in package.json)

```bash
make setup                 # uv sync --frozen && pnpm install --frozen-lockfile
cp .env.example .env       # optional; the defaults are already local (placeholders only)
```

## Common tasks

| Task | Command |
|---|---|
| Lint and format check | `make lint` (`make format` to fix Python formatting) |
| Python tests | `make test` (all), `make test-integration` (dbt builds, publication, benchmark) |
| Real-data tests | `GEI_LEGACY_DATA_DIR=<legacy>/data make test-realdata` |
| dbt parse + fixture builds | `make dbt` |
| Worker | `make worker` (typecheck, vitest, `wrangler deploy --dry-run`) |
| Web | `make web` (typecheck, ESLint, vitest, build) |
| End-to-end | `make e2e`: Playwright against `wrangler dev --local`, seeded from fixtures/snapshot. First run: `pnpm -C web exec playwright install chromium`. |
| Everything CI runs | `make check-all` |

## Run the pipeline locally

```bash
make pipeline-local
```

This target:

- writes 372 synthetic hourly archives (2 complete weeks plus 36 hours);
- runs three backfill windows (a full rebuild, then two incremental runs);
- runs a retention dry run.

State goes to `.local/fixtures/` (`store/`, `metadata.db`). Run the same target again to see
a no-op.

On real archives, with the default `.local/store` and `.local/metadata.db`:

```bash
uv run gei db migrate
uv run gei ingest-dir --source <dir with YYYY-MM-DD-H.json.gz>
uv run gei silver run
uv run gei gold run
uv run gei verify-equivalence --legacy-silver <legacy>/data/silver/events   # optional
```

`uv run gei pipeline run --mode backfill --source <dir>` does the three steps in one run,
under the lock.

## Serve the dashboards locally

```bash
make dev                                         # golden fixture snapshot
make dev SNAPSHOT_DIR=.local/fixtures/store      # the snapshot built by make pipeline-local
```

`make dev` does the following:

- builds `web/dist` if missing;
- seeds the local R2 bucket and D1 database (`worker/scripts/seed-local.mjs`: `gold/`
  objects, D1 migrations, sample `pipeline_runs`);
- starts `wrangler dev --local --var ENVIRONMENT:development` on http://localhost:8787.

With `ENVIRONMENT=development` and the Access settings empty, the JWT check is skipped. This
cannot happen in production. For SPA hot reload, `pnpm -C web dev` serves the UI with Vite.

## Benchmark

```bash
make benchmark                                    # data/bronze if present, else the event fixture
make benchmark BENCH_BRONZE=<dir>                 # any GH Archive directory (read only)
```

The result is JSON at `.local/benchmark-result.json` (method: docs/benchmark-results.md).

## Failure injection

Set `GEI_FAIL_AT` to one of `after_bronze_upload`, `after_silver_upload`,
`after_gold_upload`, `before_pointer` or `after_pointer` to crash at that boundary. Then
rerun without it and watch the recovery (docs/operations-runbook.md).

## Regenerating the golden snapshot

`fixtures/snapshot/` is the contract consumed by the Worker and web tests. It is
byte-reproducible:

```bash
uv run gei export-fixture-snapshot --out <new empty dir>
```

The model fingerprint covers every file under `dbt/models`, `dbt/tests` and `dbt/macros`,
including `.md` docs. Changing any of them changes the snapshot's version id, so the
snapshot and the web tests that reference its version id must be regenerated together.

## Cleaning up

`make clean-local` removes `.local/fixtures` and `.wrangler/dev`. It never touches `data/`.

# GitHub Engineering Intelligence (GEI)

GEI turns the public GitHub event stream from [GH Archive](https://www.gharchive.org/) into
engineering analytics: repository activity, contributors and retention, pull request and
issue lifecycles, technology trends, repository health and training candidates ranked by
momentum. It is built to run on free tiers, at a target cost of $0/month:

- **Pipeline:** Python + DuckDB + dbt-duckdb, scheduled by GitHub Actions.
- **Storage:** Cloudflare R2 holds the Bronze, Silver and Gold objects; Cloudflare D1 holds
  pipeline metadata.
- **Serving:** one Cloudflare Worker serves both the JSON API and the React dashboards
  (Workers Static Assets), behind Cloudflare Access.

Status: the code, tests, workflows and deployment guide are complete. **Nothing is deployed
yet.** Creating the Cloudflare resources and GitHub secrets is a manual, documented step
(docs/deployment.md).

## Architecture

```mermaid
flowchart LR
  GHA[GH Archive<br/>hourly .json.gz] -->|ingest, validate, sha256| B[(R2 bronze/)]
  B -->|DuckDB: parse, quarantine,<br/>deterministic dedup| S[(R2 silver/)]
  S -->|dbt-duckdb on a temporary DuckDB<br/>+ persisted Gold state| G[(R2 gold/objects<br/>+ snapshots)]
  G -->|CAS| P[gold/current.json]
  subgraph Actions[GitHub Actions: pipeline.yml every 6 h]
    B
    S
    G
  end
  M[(D1 metadata:<br/>archives, partitions,<br/>publications, runs, lock)] --- Actions
  P --> W[Cloudflare Worker<br/>/api/* + SPA assets]
  M -->|read-only queries| W
  U[Browser] -->|Cloudflare Access| W
```

- Each run ingests new hours, rebuilds only the affected Silver dates, then refreshes Gold
  for those dates on top of persisted state.
- Gold is published as an immutable, versioned snapshot. The single pointer
  `gold/current.json` is advanced by a conditional PUT (compare-and-swap), so readers never
  see a mix of two snapshots.
- More detail: [docs/architecture.md](docs/architecture.md).

## Quickstart (local, no cloud account needed)

Prerequisites: [uv](https://docs.astral.sh/uv/) (Python 3.12), Node >= 22 and pnpm 11.

```bash
make setup            # uv sync --frozen && pnpm install --frozen-lockfile
make test             # pytest: unit + integration (dbt builds included)
make pipeline-local   # synthetic GH Archive hours -> Bronze -> Silver -> Gold in .local/fixtures
make dev              # build the SPA, seed local R2/D1 from fixtures/snapshot, wrangler dev --local
# open http://localhost:8787
make dev SNAPSHOT_DIR=.local/fixtures/store   # serve the snapshot the local pipeline just built
```

Other targets: `make lint`, `make dbt`, `make worker`, `make web`, `make e2e`,
`make benchmark`, `make check-all` (run `make help` for the list). Local runs use a
filesystem object store and SQLite. `wrangler dev --local` never talks to Cloudflare. See
[docs/local-development.md](docs/local-development.md).

The `gei` CLI drives the pipeline (`uv run gei --help`): `db migrate`, `ingest`, `ingest-dir`,
`backfill`, `silver run`, `gold run`, `pipeline run`, `retention`, `budget check`,
`verify-equivalence`, `benchmark` and more.

## Project layout

```
src/github_engineering_intelligence/   Python pipeline (gei CLI)
  storage/      ObjectStore: local filesystem and R2 (S3 API, conditional writes)
  metadata/     MetadataStore over SQLite (local) or the D1 HTTP API; migrations runner
  ingestion/    GH Archive download, validation, Bronze ingest, backfill, scheduling
  silver/       DuckDB Silver build: parsing, quarantine, dedup, incremental planner
  gold/         dbt runner, state, exporter, publisher (manifest + CAS pointer), reader
  coverage/     168-hour weekly coverage and verified coverage
  ops/          budgets, retention, lock, failpoints, benchmark
dbt/                  dbt-duckdb project: staging, intermediate, marts, dashboards, tests
migrations/d1/        D1 schema (applied by wrangler remotely, by the Python runner locally)
config/               budgets.yml, analytics.yml, technology_rules.yml
worker/               Cloudflare Worker (TypeScript): API, Access JWT check, snapshot reader
web/                  React + Vite dashboards, Vitest and Playwright tests
fixtures/snapshot/    deterministic golden Gold snapshot used by Worker and web tests
tests/                pytest suites (unit, integration, realdata)
.github/workflows/    ci.yml, pipeline.yml, deploy.yml
docs/                 architecture, decisions, operations and cost documentation
```

## Documentation

| Topic | Document |
|---|---|
| Components and data flow | [architecture.md](docs/architecture.md) |
| Decisions and trade-offs (ADRs) | [architecture-decisions.md](docs/architecture-decisions.md) |
| What changed from the legacy stack | [migration-plan.md](docs/migration-plan.md) |
| Cloudflare and GitHub setup (exact commands) | [deployment.md](docs/deployment.md) |
| Local development | [local-development.md](docs/local-development.md) |
| Snapshot layout and dataset contracts | [data-models.md](docs/data-models.md) |
| Every dashboard metric and its caveats | [metric-definitions.md](docs/metric-definitions.md) |
| Quality rules and source data findings | [data-quality.md](docs/data-quality.md) |
| Free tiers, budgets and retention | [cost-management.md](docs/cost-management.md) |
| Failures, recovery, backfill, rollback | [operations-runbook.md](docs/operations-runbook.md) |
| Measured runtime, memory and sizes | [benchmark-results.md](docs/benchmark-results.md) |
| Project narrative | [case-study.md](docs/case-study.md) |

## Cost

The design targets $0/month. GitHub Actions standard runners are free for public
repositories. Measured sizes put the estimated steady-state R2 storage at about 2.2 GB of
the 10 GB free tier, and the pipeline stops uploads at 9.5 GB. Workers, D1 and Access are
designed to stay within their free plans. Two caveats:

- R2 needs a one-time subscription checkout with a payment method, even on the free tier.
  Adding one is the account owner's decision.
- The estimates rest on local benchmarks, not on production measurements.

Details: [docs/cost-management.md](docs/cost-management.md) and
[docs/benchmark-results.md](docs/benchmark-results.md).

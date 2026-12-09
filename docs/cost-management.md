# Cost management

Target: $0/month. Every limit the pipeline enforces lives in config/budgets.yml.

## Free tiers

| Service | Free allowance relied on | Source | GEI usage (estimate, docs/benchmark-results.md) |
|---|---|---|---|
| GitHub Actions | Standard runners free for public repositories | Contract (repository is public) | about 77 min/month build bound; tracked only |
| R2 storage | 10 GB-month | Contract; `r2.free_gb` | about 2.19 GB steady state; warn 8 GB, hard stop 9.5 GB |
| R2 Class A ops (writes, lists) | 1,000,000/month | Contract; `r2.class_a_monthly_free` | about 13,920/month (pipeline) |
| R2 Class B ops (reads, heads) | 10,000,000/month | Contract; `r2.class_b_monthly_free` | about 13,680/month (pipeline) plus dashboard reads |
| R2 egress | Not billed for R2 | Cloudflare R2 pricing | Worker reads use the binding |
| Worker static asset requests | Free; they do not invoke the Worker | Contract (D1/C16) | `run_worker_first` covers only `/api/*` |
| Workers requests, D1 reads, writes and storage, Access seats | Free plan limits | Cloudflare docs, **not re-verified in this ticket**; check current pricing before relying on them | D1 written: about 72 rows/run (288/day), budgeted at 50,000/day; D1 read budget 4,000,000/day |

R2 requires a subscription checkout with a payment method even on the free tier
(docs/deployment.md step 2).

## config/budgets.yml

| Key | Value | Effect |
|---|---|---|
| `r2.warn_gb` / `r2.hard_gb` / `r2.free_gb` | 8 / 9.5 / 10 | Every upload is checked first (`UploadBudget.reserve`). |
| `pipeline.max_archives_scheduled` / `max_archives_backfill` | 12 / 168 | Hours per run. Dispatch inputs are capped by these. |
| `pipeline.max_runtime_minutes` / `gold_reserve_minutes` | 60 / 15 | Ingestion stops early enough to leave time for Gold. `budget_minutes` can shorten the run but never extend it. |
| `pipeline.lock_ttl_minutes` / `stale_processing_minutes` | 90 / 90 | Lease lock; recovery of crashed archives (stale must be <= lock TTL). |
| `d1.rows_written_per_day` / `rows_read_per_day` | 50,000 / 4,000,000 | Per-run estimate checked against the daily write budget. |
| `retention.*` | see below | Object retention. |
| `dashboard.*` | 90 days, top 100 contributors, 5,000 repositories, 64 shards, 2 MB per payload | Bounds payload sizes (checked before publishing). |
| `ingest.min_valid_line_ratio` | 0.99 | An archive with fewer valid JSON lines is rejected. |

GB means 10^9 bytes, which is conservative compared with GiB.

## Warn and hard-stop thresholds

- **Below 8 GB:** normal operation.
- **Warn, used + planned above 8 GB:**
  - The upload proceeds.
  - The warning is recorded in the run stats (`budget_warnings`), the step summary and the
    Pipeline dashboard (`budgets.level = warn`).
  - Act now: apply retention or shorten retention periods.
- **Hard stop, used + planned above 9.5 GB:**
  - `BudgetExceededError` is raised before the upload.
  - The run is recorded as `stopped_budget` with exit code 3. The workflow fails, which
    notifies the repository owner.
  - Nothing partial is published: readers keep the current snapshot.
  - `gei budget check` in pipeline.yml also stops before the pipeline starts.

## Retention

Retention is a dry run by default (`gei retention`). It deletes only with `--apply`, or in
scheduled runs when the environment variable `GEI_RETENTION_APPLY=true` is set.

| Layer | Deleted when | Never deleted |
|---|---|---|
| Bronze | older than 14 days, transformed with the current hash, and every event date folded into published Gold | archives still needed by Silver |
| Silver current partitions | event date older than 45 days and folded into the published Gold version | partitions not yet folded |
| Superseded Silver, duplicates, quarantine | older than a 2-day grace period | |
| Gold objects and manifests | not referenced by the current manifest or the 3 previous ones, and older than 7 days | `gold/current.json`, current + 3 previous snapshots |

Every planned deletion lists the key, layer, reason and size (`--verbose`), and so does
every protected object. Behaviour is covered by tests/test_retention.py.

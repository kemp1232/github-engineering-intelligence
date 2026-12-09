# Data quality

## Checks per layer

| Layer | Check | Where |
|---|---|---|
| Bronze | gzip integrity, non-empty, at least 99% of non-blank lines parse to a JSON object, sha256, upload verified by HEAD (size + sha256) | ingestion/archive.py, ingestion/bronze.py |
| Silver | quarantine rules (below), deterministic dedup, reconciliation | silver/parse.py, silver/quality.py, silver/builder.py |
| Gold | dbt schema tests + singular tests (242 nodes on real data, 0 failures), Gold vs Silver reconciliation for affected dates, grain uniqueness, coverage eligibility, lifecycle validity, retention bounds | dbt/models/**/*.yml, dbt/tests |
| Publication | every object HEADed for size and sha256, row counts versus the manifest, payload bounds, clean dbt result, all before the pointer CAS | gold/publisher.py |
| Serving | manifest sha256 checked against the pointer; object size and envelope (dataset, snapshot_version) checked; 503 on mismatch | worker/src/snapshot.ts |

### Silver quarantine rules (first match wins, order preserved from legacy)

1. `malformed_json`
2. `missing_event_id`
3. `missing_event_type`
4. `invalid_event_timestamp`
5. `missing_repo_id`
6. `missing_repo_name`
7. `missing_actor_id`

Quarantined rows keep the raw line (`corrupt_record`) under `silver/quarantine/`.

### Dedup and reconciliation

- One row per `event_id` is kept, choosing the earliest `(archive_hour, source_line)`.
  Losers are stored, so incremental rebuilds equal full rebuilds.
- Reconciliation:
  - per archive: raw = valid + quarantined;
  - per date: winners + losers = base + new;
  - per run: raw = clean + invalid + duplicate.

  A violation aborts the run before anything is committed.

## Source data findings (real GH Archive, November 2026)

Measured on the 25 local archives (plan C1/C2):

- **Volume:** 117,750 lines (about 4,400-4,900 events per hour). No blank lines, no invalid
  JSON, no duplicate event_ids within a file.
- **One quarantined row:** `missing_repo_id`. This matches the legacy PySpark output.
- **Event types present:**
  - PullRequest, IssueComment, Issues, PullRequestReview, PullRequestReviewComment;
  - Watch, Release, Fork, Member, CommitComment, Gollum, Public, Discussion.

  **PushEvent, CreateEvent and DeleteEvent do not occur**, so push counts are 0 because the
  source does not contain them, not because nobody pushed.
- **PullRequestEvent payloads:**
  - `payload.pull_request` contains only `id` and `number` (2,062 of 2,062 events in
    `2026-11-01-0`).
  - `merged`, `merged_at`, `created_at`, `closed_at` and `state` are absent.
  - Actions in that file: opened 854, **merged 554**, labeled 521, unlabeled 47, closed 46,
    assigned 35, reopened 5.
  - Therefore merges are detected with `action = 'merged'`, and `closed` means closed
    without a merge.
  - Silver keeps the `pr_state`, `pr_merged` and `pr_*_at` columns for compatibility. They
    are always NULL, and Gold never uses them.
- **IssuesEvent payloads:** `payload.issue` carries id, number, state, created_at and
  closed_at in 720 of 720 events.

## Coverage

- A week is complete only with 168 verified hours.
- Retention, growth, health and training values require complete weeks and are `null`
  otherwise.
- The 25-hour real-data snapshot therefore has 0 complete weeks, and all its scored
  candidates are `insufficient_evidence`. That is the expected behavior.

## Known limitations

- Lifecycle state keeps PRs and issues active within 365 days
  (`gold.lifecycle_lookback_days`).
- Model changes after Silver retention leave older state rows on the previous model
  (ADR-012).
- The `[bot]` suffix heuristic misses bots without that suffix.

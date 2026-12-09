# Operations runbook

All commands run from the repository root. Production commands need the environment
variables from `.env.example`, set to real values in your shell, never in a committed file:

- `GEI_STORE_BACKEND=r2` and `GEI_METADATA_BACKEND=d1`;
- `R2_*`, `CLOUDFLARE_ACCOUNT_ID`, `D1_DATABASE_ID` and `CLOUDFLARE_API_TOKEN`.

Usually it is simpler to dispatch `pipeline.yml`.

| Exit code of `gei pipeline run` | Meaning |
|---|---|
| 0 | `succeeded` or `no_op` |
| 1 | failed (see the `error` field of the run summary or of the `pipeline_runs` row) |
| 2 | skipped: another run holds the lock |
| 3 | stopped by budget before exceeding config/budgets.yml |

## First-deploy verification

R2 conditional writes (`If-None-Match: *`, `If-Match`) and D1 batch atomicity have been
verified only against a stubbed S3 client and a fake HTTP session. Run this once after
deployment steps 1-8, before the first real pipeline run. It writes and deletes one object
under `selftest/` and touches no pipeline data.

```bash
uv run python - <<'EOF'
from github_engineering_intelligence.config import load_settings
from github_engineering_intelligence.storage.r2 import R2ObjectStore
from github_engineering_intelligence.storage.base import PreconditionFailedError
from github_engineering_intelligence.metadata.factory import make_metadata

s = load_settings()
store = R2ObjectStore.from_settings(s)
key = "selftest/conditional-put.txt"
first = store.put_if_absent(key, b"one")
try:
    store.put_if_absent(key, b"two"); raise SystemExit("FAIL: put_if_absent overwrote")
except PreconditionFailedError:
    print("ok: If-None-Match rejected the second create")
second = store.put_if_match(key, b"two", first.etag)
try:
    store.put_if_match(key, b"three", first.etag); raise SystemExit("FAIL: stale If-Match accepted")
except PreconditionFailedError:
    print("ok: If-Match with a stale ETag was rejected")
assert store.get(key) == b"two" and store.head(key).sha256 == second.sha256
store.delete(key); print("ok: R2 conditional writes behave as expected")

meta = make_metadata(s)
ex = meta.ex
try:
    ex.batch([("INSERT INTO pipeline_lock (name, owner, acquired_at, expires_at) VALUES (?, ?, ?, ?)",
               ["selftest", "selftest", "2000-01-01T00:00:00Z", "2000-01-01T00:00:00Z"]),
              ("INSERT INTO no_such_table VALUES (1)", [])])
    raise SystemExit("FAIL: batch with a failing statement succeeded")
except Exception as error:
    print(f"batch failed as expected: {type(error).__name__}")
rows = ex.query("SELECT count(*) AS n FROM pipeline_lock WHERE name = ?", ["selftest"])
assert rows[0]["n"] == 0, "FAIL: D1 batch was not atomic"
print("ok: D1 batch is atomic")
EOF
```

If either check fails, do **not** run the pipeline. CAS-based publication and the
one-batch Silver commit depend on these semantics. Open an issue with the output.

## Run failed (exit 1)

1. Read the step summary of the run, or query the run row:
   `wrangler d1 execute gei-metadata --remote --command "SELECT run_id, status, error FROM pipeline_runs ORDER BY started_at DESC LIMIT 5"`.
2. Fix the cause, then re-dispatch or wait for the next schedule. Every stage is idempotent:
   - identical Bronze is `unchanged`;
   - Silver objects are put-if-absent;
   - Gold with an unchanged digest is a no-op.

## Failure between stages (failpoint recovery)

Failpoints (`GEI_FAIL_AT`, tests only) model crashes at each boundary. In production a
runner crash behaves the same way:

| Crash after | State left behind | Recovery on the next run |
|---|---|---|
| Bronze upload, before D1 success | archive row `processing` | After `stale_processing_minutes` (90, at most `lock_ttl_minutes`), `recover_stale_processing` marks it `failed`, and it is re-selected (up to 6 attempts). |
| Silver upload, before the D1 commit | orphan Silver objects | D1 still points to the old versions; the run recomputes and reuses the same keys. Orphans are removed by retention. |
| Gold upload, before the pointer | orphan Gold objects + a `staged`/`validated` row | Readers keep the old snapshot; reconcile marks the row `failed`; the run rebuilds. |
| Pointer moved, before D1 publish | D1 lags the pointer | `reconcile_publications` marks the pointer's version `published`. |

## Lock stuck

The lock is a D1 lease (`pipeline_lock`, TTL `lock_ttl_minutes` = 90). An expired lease is
taken over automatically, so normally you only wait. If you are certain that no run is
active (`gh run list --workflow pipeline.yml`):

```bash
pnpm -C worker exec wrangler d1 execute gei-metadata --remote --command \
  "SELECT name, owner, expires_at FROM pipeline_lock"
pnpm -C worker exec wrangler d1 execute gei-metadata --remote --command \
  "DELETE FROM pipeline_lock WHERE name = '<name>' AND owner = '<owner shown above>'"
```

## Rerun

Re-dispatch `pipeline.yml` with the same inputs. The rerun picks up whatever is pending and
is otherwise a no-op. A run skipped because of the lock (exit 2) needs no action.

## Backfill

```bash
gh workflow run pipeline.yml -f mode=backfill -f start=2026-11-01T00 -f end=2026-11-08T00
```

- The range is end-exclusive full hours, at most 168 per run. Split longer ranges.
- Use `dry_run=true` first to see the planned hours and an operations estimate.
- Each run publishes one Gold snapshot.

## Repair

Rebuild given Silver dates from their Bronze archives, for example after a fix in parsing:

```bash
gh workflow run pipeline.yml -f mode=repair -f repair_dates=2026-11-02,2026-11-03
```

- Fails with `repair_requires_bronze` if Bronze for those dates was already removed by
  retention (14 days). Backfill those hours again first.
- `schema_upgrade_requires_bronze` and `state_upgrade_requires_backfill` have the same
  remedy.
- To drop an archive's rows, mark it removed with `gei bronze remove --hour <hour>` (run
  locally with production environment variables), then run the pipeline.

## Rollback

See [deployment.md#rollback](deployment.md#rollback): Worker code with `wrangler rollback`,
and data by repointing `gold/current.json` to a previous manifest.

## Budget exceeded (exit 3)

- The run was recorded `stopped_budget`, and nothing was uploaded past the limit.
- Check usage with `uv run gei budget check` (production environment variables).
- Then preview retention with `uv run gei retention --verbose` and apply it with
  `uv run gei retention --apply`, or set `GEI_RETENTION_APPLY=true`.
- Only raise `hard_gb` in config/budgets.yml if you accept paid storage.
- See [cost-management.md](cost-management.md).

## CAS lost

`gold pointer CAS lost` means another publisher moved the pointer during the run. This can
only happen if two runs bypassed both the lock and the concurrency group. Nothing was
published by the losing run, so the next run starts from the new pointer.

## Scheduled runs stopped

GitHub disables schedules in repositories without activity for 60 days. Re-enable with
`gh workflow enable pipeline.yml`.

## Updating pinned actions

Workflows pin every third-party action to a commit SHA with a `# vX.Y.Z` comment. To update
one, resolve the tag with `git ls-remote https://github.com/<owner>/<repo> refs/tags/<tag>`.
For annotated tags, use the `^{}` (dereferenced) commit. Then edit the SHA and comment
together.

-- Deterministic pipeline_runs rows for local development and Playwright e2e (wrangler dev --local).
-- Applied by worker/scripts/seed-local.mjs after the D1 migrations. Idempotent.
INSERT OR REPLACE INTO pipeline_runs (run_id, trigger, status, started_at, finished_at, git_sha, stats, error) VALUES
  ('fixture-run-0001', 'backfill', 'succeeded', '2026-11-30T18:00:00Z', '2026-11-30T18:42:10Z', 'fixture',
   '{"archives_ingested":384,"archives_missing":0,"silver_partitions":16,"gold_strategy":"full_rebuild"}', NULL),
  ('fixture-run-0002', 'schedule', 'stopped_budget', '2026-12-01T00:00:00Z', '2026-12-01T00:01:05Z', 'fixture',
   '{"reason":"max_archives_per_run reached","archives_ingested":0}', NULL),
  ('fixture-run-0003', 'schedule', 'failed', '2026-12-01T06:00:00Z', '2026-12-01T06:03:40Z', 'fixture',
   '{"archives_ingested":2}', 'Archive download failed after 4 attempts (HTTP 503).'),
  ('fixture-run-0004', 'schedule', 'succeeded', '2026-12-01T12:00:00Z', '2026-12-01T12:09:31Z', 'fixture',
   '{"archives_ingested":6,"silver_partitions":1,"gold_strategy":"incremental"}', NULL),
  ('fixture-run-0005', 'schedule', 'no_op', '2026-12-01T18:00:00Z', '2026-12-01T18:00:48Z', 'fixture',
   '{"archives_ingested":0,"gold_strategy":"no_refresh"}', NULL);

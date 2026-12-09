-- GEI pipeline metadata schema (Cloudflare D1 / SQLite).
-- Applied by `wrangler d1 migrations apply` (migrations_table = schema_migrations) in production
-- and by `gei db migrate` (Python runner) for local SQLite. Timestamps are ISO-8601 UTC
-- strings `YYYY-MM-DDTHH:MM:SSZ`; JSON columns hold JSON text.

CREATE TABLE archives (
  archive_hour      TEXT PRIMARY KEY CHECK (archive_hour GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:00:00Z'),
  source_url        TEXT NOT NULL,
  object_key        TEXT,
  content_hash      TEXT CHECK (content_hash IS NULL OR length(content_hash) = 64),
  size_bytes        INTEGER CHECK (size_bytes IS NULL OR size_bytes > 0),
  line_count        INTEGER CHECK (line_count IS NULL OR line_count >= 0),
  status            TEXT NOT NULL CHECK (status IN ('processing','success','missing','failed')),
  attempt_count     INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
  error_message     TEXT,
  event_dates       TEXT CHECK (event_dates IS NULL OR json_valid(event_dates)),
  lease_owner       TEXT,
  ingested_at       TEXT,
  object_deleted_at TEXT,
  updated_at        TEXT NOT NULL,
  CHECK (status <> 'success' OR (object_key IS NOT NULL AND content_hash IS NOT NULL AND size_bytes IS NOT NULL))
);
CREATE INDEX idx_archives_status_updated ON archives(status, updated_at);

CREATE TABLE archive_transformations (
  archive_hour      TEXT PRIMARY KEY,
  content_hash      TEXT NOT NULL,
  silver_version    INTEGER NOT NULL,
  event_dates       TEXT NOT NULL CHECK (json_valid(event_dates)),
  raw_count         INTEGER NOT NULL CHECK (raw_count >= 0),
  valid_count       INTEGER NOT NULL CHECK (valid_count >= 0),
  quarantined_count INTEGER NOT NULL CHECK (quarantined_count >= 0),
  duplicate_count   INTEGER NOT NULL CHECK (duplicate_count >= 0),
  quarantine_key    TEXT,
  run_id            TEXT,
  transformed_at    TEXT NOT NULL,
  CHECK (raw_count = valid_count + quarantined_count),
  CHECK (duplicate_count <= valid_count)
);

CREATE TABLE silver_partitions (
  event_date          TEXT PRIMARY KEY CHECK (event_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  object_key          TEXT,
  row_count           INTEGER NOT NULL CHECK (row_count >= 0),
  content_hash        TEXT,
  duplicates_key      TEXT,
  duplicate_row_count INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_row_count >= 0),
  version             INTEGER NOT NULL CHECK (version >= 1),
  schema_version      INTEGER NOT NULL,
  source_archives     TEXT NOT NULL CHECK (json_valid(source_archives)),
  folded_gold_version TEXT,
  folded_version      INTEGER,
  object_deleted_at   TEXT,
  updated_at          TEXT NOT NULL,
  CHECK ((row_count = 0) = (object_key IS NULL))
);

CREATE TABLE gold_publications (
  version_id           TEXT PRIMARY KEY,
  previous_version_id  TEXT,
  manifest_key         TEXT NOT NULL,
  manifest_sha256      TEXT NOT NULL,
  status               TEXT NOT NULL CHECK (status IN ('staged','validated','published','failed','superseded')),
  strategy             TEXT NOT NULL CHECK (strategy IN ('full_rebuild','incremental','coverage_only')),
  run_id               TEXT,
  created_at           TEXT NOT NULL,
  validated_at         TEXT,
  published_at         TEXT,
  row_counts           TEXT NOT NULL CHECK (json_valid(row_counts)),
  model_fingerprint    TEXT NOT NULL,
  coverage_fingerprint TEXT NOT NULL,
  error_message        TEXT
);
CREATE UNIQUE INDEX uq_gold_single_published ON gold_publications(status) WHERE status = 'published';
CREATE INDEX idx_gold_created ON gold_publications(created_at);

CREATE TABLE pipeline_runs (
  run_id      TEXT PRIMARY KEY,
  trigger     TEXT NOT NULL CHECK (trigger IN ('schedule','backfill','repair','manual','test')),
  status      TEXT NOT NULL CHECK (status IN ('running','succeeded','failed','stopped_budget','skipped_locked','no_op')),
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  git_sha     TEXT,
  stats       TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(stats)),
  error       TEXT
);
CREATE INDEX idx_runs_started ON pipeline_runs(started_at);

CREATE TABLE pipeline_lock (
  name        TEXT PRIMARY KEY,
  owner       TEXT NOT NULL,
  acquired_at TEXT NOT NULL,
  expires_at  TEXT NOT NULL
);

CREATE TABLE data_quality_results (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id     TEXT NOT NULL,
  scope      TEXT NOT NULL CHECK (scope IN ('archive','partition','gold')),
  subject    TEXT NOT NULL,
  check_name TEXT NOT NULL,
  status     TEXT NOT NULL CHECK (status IN ('pass','warn','fail')),
  observed   REAL,
  expected   REAL,
  details    TEXT CHECK (details IS NULL OR json_valid(details)),
  created_at TEXT NOT NULL
);
CREATE INDEX idx_dq_run ON data_quality_results(run_id);

CREATE TABLE storage_usage (
  captured_at  TEXT NOT NULL,
  prefix       TEXT NOT NULL CHECK (prefix IN ('bronze/','silver/','gold/','total')),
  object_count INTEGER NOT NULL CHECK (object_count >= 0),
  total_bytes  INTEGER NOT NULL CHECK (total_bytes >= 0),
  PRIMARY KEY (captured_at, prefix)
);

CREATE TABLE coverage_weeks (
  week_start        TEXT PRIMARY KEY,
  expected_hours    INTEGER NOT NULL CHECK (expected_hours = 168),
  ingested_hours    INTEGER NOT NULL,
  transformed_hours INTEGER NOT NULL,
  verified_hours    INTEGER NOT NULL CHECK (verified_hours BETWEEN 0 AND 168),
  verified_pct      REAL NOT NULL CHECK (verified_pct BETWEEN 0 AND 100),
  status            TEXT NOT NULL CHECK (status IN ('complete','partial','missing')),
  gold_version_id   TEXT,
  updated_at        TEXT NOT NULL
);

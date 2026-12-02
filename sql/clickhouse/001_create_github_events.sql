
CREATE TABLE IF NOT EXISTS github_analytics.github_events
(
    -- Event identity
    event_id String,
    event_type LowCardinality(String),
    event_at DateTime64(6, 'UTC'),
    is_public Nullable(Bool),

    -- Actor information
    actor_id Int64,
    actor_login Nullable(String),

    -- Repository information
    repo_id Int64,
    repo_name String,

    -- Organization information
    org_id Nullable(Int64),
    org_login Nullable(String),

    -- Event action
    action LowCardinality(Nullable(String)),

    -- Issue information
    issue_id Nullable(Int64),
    issue_number Nullable(Int64),
    issue_state LowCardinality(Nullable(String)),
    issue_created_at Nullable(DateTime64(6, 'UTC')),
    issue_closed_at Nullable(DateTime64(6, 'UTC')),

    -- Pull request information
    pr_id Nullable(Int64),
    pr_number Nullable(Int64),
    pr_state LowCardinality(Nullable(String)),
    pr_merged Nullable(Bool),
    pr_created_at Nullable(DateTime64(6, 'UTC')),
    pr_closed_at Nullable(DateTime64(6, 'UTC')),
    pr_merged_at Nullable(DateTime64(6, 'UTC')),

    -- Data lineage
    source_file String,

    -- Time dimensions
    event_hour UInt8,
    event_date Date,

    -- Data integrity constraints
    CONSTRAINT valid_event_hour
        CHECK event_hour <= 23,

    CONSTRAINT consistent_event_date
        CHECK event_date = toDate(event_at),

    CONSTRAINT consistent_event_hour
        CHECK event_hour = toHour(event_at)
)
ENGINE = MergeTree
PARTITION BY event_date
ORDER BY (repo_id, event_at, event_id);

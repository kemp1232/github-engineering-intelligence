
-- Initial load only.
-- Do not execute against an already populated table.

SET insert_null_as_default = 0;

SELECT throwIf(
    count() > 0,
    'Initial load requires an empty destination table'
)
FROM github_analytics.github_events;

INSERT INTO github_analytics.github_events
(
    event_id,
    event_type,
    event_at,
    is_public,
    actor_id,
    actor_login,
    repo_id,
    repo_name,
    org_id,
    org_login,
    action,
    issue_id,
    issue_number,
    issue_state,
    issue_created_at,
    issue_closed_at,
    pr_id,
    pr_number,
    pr_state,
    pr_merged,
    pr_created_at,
    pr_closed_at,
    pr_merged_at,
    source_file,
    event_hour,
    event_date
)
SELECT
    event_id,
    event_type,
    CAST(event_at AS DateTime64(6, 'UTC')),
    is_public,
    actor_id,
    actor_login,
    repo_id,
    repo_name,
    org_id,
    org_login,
    action,
    issue_id,
    issue_number,
    issue_state,
    CAST(issue_created_at AS Nullable(DateTime64(6, 'UTC'))),
    CAST(issue_closed_at AS Nullable(DateTime64(6, 'UTC'))),
    pr_id,
    pr_number,
    pr_state,
    pr_merged,
    CAST(pr_created_at AS Nullable(DateTime64(6, 'UTC'))),
    CAST(pr_closed_at AS Nullable(DateTime64(6, 'UTC'))),
    CAST(pr_merged_at AS Nullable(DateTime64(6, 'UTC'))),
    source_file,
    accurateCast(event_hour, 'UInt8'),
    event_date
FROM file(
    'silver/events/event_date=*/*.parquet',
    Parquet
);

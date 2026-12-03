
-- Test 1: Total record reconciliation

SELECT
    (
        SELECT count()
        FROM file(
            'silver/events/event_date=*/*.parquet',
            Parquet
        )
    ) AS silver_count,

    (
        SELECT count()
        FROM github_analytics.github_events
    ) AS clickhouse_count,

    silver_count = clickhouse_count AS counts_match;


-- Test 2: Events missing from ClickHouse

SELECT count() AS missing_events
FROM file(
    'silver/events/event_date=*/*.parquet',
    Parquet
) AS silver
LEFT ANTI JOIN github_analytics.github_events AS target
    ON silver.event_id = target.event_id;


-- Test 3: Unexpected events in ClickHouse

SELECT count() AS unexpected_events
FROM github_analytics.github_events AS target
LEFT ANTI JOIN file(
    'silver/events/event_date=*/*.parquet',
    Parquet
) AS silver
    ON target.event_id = silver.event_id;


-- Test 4: Duplicate event IDs

SELECT
    count() - uniqExact(event_id) AS duplicate_events
FROM github_analytics.github_events;


-- Test 5: Column-level reconciliation

SELECT
    count() AS compared_events,

    countIf(
        NOT isNotDistinctFrom(
            silver.event_type, target.event_type
        )
        OR NOT isNotDistinctFrom(
            silver.event_at, target.event_at
        )
        OR NOT isNotDistinctFrom(
            silver.is_public, target.is_public
        )
        OR NOT isNotDistinctFrom(
            silver.actor_id, target.actor_id
        )
        OR NOT isNotDistinctFrom(
            silver.actor_login, target.actor_login
        )
        OR NOT isNotDistinctFrom(
            silver.repo_id, target.repo_id
        )
        OR NOT isNotDistinctFrom(
            silver.repo_name, target.repo_name
        )
        OR NOT isNotDistinctFrom(
            silver.org_id, target.org_id
        )
        OR NOT isNotDistinctFrom(
            silver.org_login, target.org_login
        )
        OR NOT isNotDistinctFrom(
            silver.action, target.action
        )
        OR NOT isNotDistinctFrom(
            silver.issue_id, target.issue_id
        )
        OR NOT isNotDistinctFrom(
            silver.issue_number, target.issue_number
        )
        OR NOT isNotDistinctFrom(
            silver.issue_state, target.issue_state
        )
        OR NOT isNotDistinctFrom(
            silver.issue_created_at, target.issue_created_at
        )
        OR NOT isNotDistinctFrom(
            silver.issue_closed_at, target.issue_closed_at
        )
        OR NOT isNotDistinctFrom(
            silver.pr_id, target.pr_id
        )
        OR NOT isNotDistinctFrom(
            silver.pr_number, target.pr_number
        )
        OR NOT isNotDistinctFrom(
            silver.pr_state, target.pr_state
        )
        OR NOT isNotDistinctFrom(
            silver.pr_merged, target.pr_merged
        )
        OR NOT isNotDistinctFrom(
            silver.pr_created_at, target.pr_created_at
        )
        OR NOT isNotDistinctFrom(
            silver.pr_closed_at, target.pr_closed_at
        )
        OR NOT isNotDistinctFrom(
            silver.pr_merged_at, target.pr_merged_at
        )
        OR NOT isNotDistinctFrom(
            silver.source_file, target.source_file
        )
        OR NOT isNotDistinctFrom(
            silver.event_hour, target.event_hour
        )
        OR NOT isNotDistinctFrom(
            silver.event_date, target.event_date
        )
    ) AS mismatched_events

FROM file(
    'silver/events/event_date=*/*.parquet',
    Parquet
) AS silver
INNER JOIN github_analytics.github_events AS target
    ON silver.event_id = target.event_id;


-- Test 6: Partition-level reconciliation

SELECT
    event_date,
    sum(silver_rows) AS silver_count,
    sum(clickhouse_rows) AS clickhouse_count,
    silver_count = clickhouse_count AS counts_match
FROM
(
    SELECT
        event_date,
        count() AS silver_rows,
        0 AS clickhouse_rows
    FROM file(
        'silver/events/event_date=*/*.parquet',
        Parquet
    )
    GROUP BY event_date

    UNION ALL

    SELECT
        event_date,
        0 AS silver_rows,
        count() AS clickhouse_rows
    FROM github_analytics.github_events
    GROUP BY event_date
)
GROUP BY event_date
ORDER BY event_date;

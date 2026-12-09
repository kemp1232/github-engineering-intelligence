-- Re-scoped (plan C11/C14): the lifecycle extract keeps every issue event dated on or after
-- the lookback cutoff (plus older events of entities still active), so repository_daily is
-- compared from the cutoff on. Older events of retained entities are added back, events
-- without an id (excluded from the lifecycle mart) are accounted for separately.
WITH w AS (

    SELECT lifecycle_cutoff FROM {{ ref('int_data_window') }}

),

combined AS (

    SELECT
        d.repo_id,
        CAST(sum(d.issues_opened) AS BIGINT) AS opened,
        CAST(sum(d.issue_closure_events) AS BIGINT) AS closed,
        CAST(sum(d.issue_reopened_events) AS BIGINT) AS reopened
    FROM {{ ref('mart_repository_daily') }} AS d
    CROSS JOIN w
    WHERE w.lifecycle_cutoff IS NULL OR d.event_date >= w.lifecycle_cutoff
    GROUP BY d.repo_id

    UNION ALL

    SELECT
        repo_id,
        -CAST(sum(opened_events) AS BIGINT),
        -CAST(sum(closed_events) AS BIGINT),
        -CAST(sum(reopened_events) AS BIGINT)
    FROM {{ ref('mart_issue_lifecycle') }}
    GROUP BY repo_id

    UNION ALL

    SELECT
        e.repo_id,
        CAST(count(*) FILTER (WHERE e.is_issue_opened) AS BIGINT),
        CAST(count(*) FILTER (WHERE e.is_issue_closed) AS BIGINT),
        CAST(count(*) FILTER (WHERE e.is_issue_reopened) AS BIGINT)
    FROM {{ ref('int_lifecycle_events') }} AS e
    CROSS JOIN w
    WHERE e.event_type = 'IssuesEvent'
        AND e.issue_id IS NOT NULL
        AND w.lifecycle_cutoff IS NOT NULL
        AND e.event_date < w.lifecycle_cutoff
    GROUP BY e.repo_id

    UNION ALL

    -- Events excluded from the lifecycle mart because of missing ids.
    SELECT
        e.repo_id,
        -CAST(count(*) FILTER (WHERE e.is_issue_opened) AS BIGINT),
        -CAST(count(*) FILTER (WHERE e.is_issue_closed) AS BIGINT),
        -CAST(count(*) FILTER (WHERE e.is_issue_reopened) AS BIGINT)
    FROM {{ ref('int_lifecycle_events') }} AS e
    WHERE e.event_type = 'IssuesEvent'
        AND e.issue_id IS NULL
    GROUP BY e.repo_id

)

SELECT
    repo_id,
    sum(opened) AS unmatched_opened,
    sum(closed) AS unmatched_closed,
    sum(reopened) AS unmatched_reopened
FROM combined
GROUP BY repo_id
HAVING
    sum(opened) != 0
    OR sum(closed) != 0
    OR sum(reopened) != 0

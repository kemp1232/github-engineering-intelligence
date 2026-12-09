-- Re-scoped (plan C11): reconciles the mart with the full-history lifecycle extract.
WITH combined AS (

    SELECT
        repo_id,
        pr_id,
        CAST(count(*) AS BIGINT) AS event_difference,
        CAST(count(*) FILTER (WHERE is_pr_opened) AS BIGINT) AS opened_difference,
        CAST(count(*) FILTER (WHERE is_pr_merged) AS BIGINT) AS merged_difference,
        CAST(count(*) FILTER (WHERE is_pr_closed) AS BIGINT) AS closed_difference,
        CAST(count(*) FILTER (WHERE is_pr_reopened) AS BIGINT) AS reopened_difference,
        CAST(count(*) FILTER (WHERE is_detected_bot) AS BIGINT) AS bot_difference,
        CAST(1 AS BIGINT) AS grain_difference
    FROM {{ ref('int_lifecycle_events') }}
    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL
    GROUP BY repo_id, pr_id

    UNION ALL

    SELECT
        repo_id,
        pr_id,
        -CAST(total_events AS BIGINT),
        -CAST(opened_events AS BIGINT),
        -CAST(merged_events AS BIGINT),
        -CAST(closed_events AS BIGINT),
        -CAST(reopened_events AS BIGINT),
        -CAST(bot_events AS BIGINT),
        CAST(-1 AS BIGINT)
    FROM {{ ref('mart_pr_lifecycle') }}

)

SELECT
    repo_id,
    pr_id,
    sum(event_difference) AS unmatched_events,
    sum(opened_difference) AS unmatched_opened,
    sum(merged_difference) AS unmatched_merged,
    sum(closed_difference) AS unmatched_closed,
    sum(reopened_difference) AS unmatched_reopened,
    sum(bot_difference) AS unmatched_bot_events,
    sum(grain_difference) AS unmatched_grain
FROM combined
GROUP BY repo_id, pr_id
HAVING
    sum(event_difference) != 0
    OR sum(opened_difference) != 0
    OR sum(merged_difference) != 0
    OR sum(closed_difference) != 0
    OR sum(reopened_difference) != 0
    OR sum(bot_difference) != 0
    OR sum(grain_difference) != 0

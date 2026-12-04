
WITH combined AS (

    SELECT
        repo_id,
        assumeNotNull(pr_id) AS pr_id,

        toInt64(count())
            AS event_difference,

        toInt64(countIf(is_pr_opened))
            AS opened_difference,

        toInt64(countIf(is_pr_merged))
            AS merged_difference,

        toInt64(countIf(is_pr_closed))
            AS closed_difference,

        toInt64(countIf(is_pr_reopened))
            AS reopened_difference,

        toInt64(countIf(is_detected_bot))
            AS bot_difference,

        toInt64(1)
            AS grain_difference

    FROM {{ ref('stg_github_events') }}

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id

    UNION ALL

    SELECT
        repo_id,
        pr_id,

        -toInt64(total_events),
        -toInt64(opened_events),
        -toInt64(merged_events),
        -toInt64(closed_events),
        -toInt64(reopened_events),
        -toInt64(bot_events),
        toInt64(-1)

    FROM {{ ref('mart_pr_lifecycle') }}

)

SELECT
    repo_id,
    pr_id,

    sum(event_difference)
        AS unmatched_events,

    sum(opened_difference)
        AS unmatched_opened,

    sum(merged_difference)
        AS unmatched_merged,

    sum(closed_difference)
        AS unmatched_closed,

    sum(reopened_difference)
        AS unmatched_reopened,

    sum(bot_difference)
        AS unmatched_bot_events,

    sum(grain_difference)
        AS unmatched_grain

FROM combined

GROUP BY
    repo_id,
    pr_id

HAVING
    unmatched_events != 0
    OR unmatched_opened != 0
    OR unmatched_merged != 0
    OR unmatched_closed != 0
    OR unmatched_reopened != 0
    OR unmatched_bot_events != 0
    OR unmatched_grain != 0

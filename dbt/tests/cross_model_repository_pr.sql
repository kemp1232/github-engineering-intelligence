
WITH combined AS (

    SELECT
        repo_id,

        toInt64(sum(prs_opened)) AS opened_diff,

        toInt64(sum(prs_merged)) AS merged_diff,

        toInt64(sum(pr_closed_events)) AS closed_diff,

        toInt64(sum(pr_reopened_events)) AS reopened_diff

    FROM {{ ref('mart_repository_daily') }}

    GROUP BY repo_id

    UNION ALL

    SELECT
        repo_id,

        -toInt64(sum(opened_events)),
        -toInt64(sum(merged_events)),
        -toInt64(sum(closed_events)),
        -toInt64(sum(reopened_events))

    FROM {{ ref('mart_pr_lifecycle') }}

    GROUP BY repo_id

    UNION ALL

    -- Account for PR events excluded from the
    -- lifecycle mart because of missing PR IDs.

    SELECT
        repo_id,

        -toInt64(countIf(is_pr_opened)),
        -toInt64(countIf(is_pr_merged)),
        -toInt64(countIf(is_pr_closed)),
        -toInt64(countIf(is_pr_reopened))

    FROM {{ ref('stg_github_events') }}

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NULL

    GROUP BY repo_id

)

SELECT
    repo_id,

    sum(opened_diff) AS unmatched_opened,
    sum(merged_diff) AS unmatched_merged,
    sum(closed_diff) AS unmatched_closed,
    sum(reopened_diff) AS unmatched_reopened

FROM combined

GROUP BY repo_id

HAVING
    unmatched_opened != 0
    OR unmatched_merged != 0
    OR unmatched_closed != 0
    OR unmatched_reopened != 0

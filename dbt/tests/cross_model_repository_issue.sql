
WITH combined AS (

    SELECT
        repo_id,

        toInt64(sum(issues_opened)) AS opened_diff,

        toInt64(sum(issue_closure_events)) AS closed_diff,

        toInt64(sum(issue_reopened_events)) AS reopened_diff

    FROM {{ ref('mart_repository_daily') }}

    GROUP BY repo_id

    UNION ALL

    SELECT
        repo_id,

        -toInt64(sum(opened_events)),
        -toInt64(sum(closed_events)),
        -toInt64(sum(reopened_events))

    FROM {{ ref('mart_issue_lifecycle') }}

    GROUP BY repo_id

    UNION ALL

    -- Account for issue events excluded from the
    -- lifecycle mart because of missing issue IDs.

    SELECT
        repo_id,

        -toInt64(countIf(is_issue_opened)),
        -toInt64(countIf(is_issue_closed)),
        -toInt64(countIf(is_issue_reopened))

    FROM {{ ref('stg_github_events') }}

    WHERE event_type = 'IssuesEvent'
        AND issue_id IS NULL

    GROUP BY repo_id

)

SELECT
    repo_id,

    sum(opened_diff) AS unmatched_opened,
    sum(closed_diff) AS unmatched_closed,
    sum(reopened_diff) AS unmatched_reopened

FROM combined

GROUP BY repo_id

HAVING
    unmatched_opened != 0
    OR unmatched_closed != 0
    OR unmatched_reopened != 0


WITH combined AS (

    SELECT
        event_date,
        repo_id,
        actor_id,

        toInt64(count())
            AS event_difference,

        toInt64(countIf(is_detected_bot))
            AS bot_difference,

        toInt64(countIf(is_pr_opened))
            AS pr_opened_difference,

        toInt64(countIf(is_pr_merged))
            AS pr_merged_difference,

        toInt64(countIf(is_issue_opened))
            AS issue_opened_difference,

        toInt64(countIf(is_issue_closed))
            AS issue_closed_difference,

        toInt64(countIf(is_star_event))
            AS star_difference,

        toInt64(1)
            AS grain_difference

    FROM {{ ref('stg_github_events') }}

    GROUP BY
        event_date,
        repo_id,
        actor_id

    UNION ALL

    SELECT
        event_date,
        repo_id,
        actor_id,

        -toInt64(total_events),
        -toInt64(bot_events),
        -toInt64(prs_opened),
        -toInt64(prs_merged),
        -toInt64(issues_opened),
        -toInt64(issue_closure_events),
        -toInt64(star_events),
        toInt64(-1)

    FROM {{ ref('mart_contributor_daily') }}

)

SELECT
    event_date,
    repo_id,
    actor_id,

    sum(event_difference)
        AS unmatched_events,

    sum(bot_difference)
        AS unmatched_bot_events,

    sum(pr_opened_difference)
        AS unmatched_pr_opened,

    sum(pr_merged_difference)
        AS unmatched_pr_merged,

    sum(issue_opened_difference)
        AS unmatched_issue_opened,

    sum(issue_closed_difference)
        AS unmatched_issue_closed,

    sum(star_difference)
        AS unmatched_star_events,

    sum(grain_difference)
        AS unmatched_grain

FROM combined

GROUP BY
    event_date,
    repo_id,
    actor_id

HAVING
    unmatched_events != 0
    OR unmatched_bot_events != 0
    OR unmatched_pr_opened != 0
    OR unmatched_pr_merged != 0
    OR unmatched_issue_opened != 0
    OR unmatched_issue_closed != 0
    OR unmatched_star_events != 0
    OR unmatched_grain != 0

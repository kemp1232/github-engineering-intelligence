-- Re-scoped (plan C11): stg holds only the affected dates, so the mart side is restricted
-- to the affected dates as well.
WITH combined AS (

    SELECT
        event_date,
        repo_id,
        actor_id,
        CAST(count(*) AS BIGINT) AS event_difference,
        CAST(count(*) FILTER (WHERE is_detected_bot) AS BIGINT) AS bot_difference,
        CAST(count(*) FILTER (WHERE is_pr_opened) AS BIGINT) AS pr_opened_difference,
        CAST(count(*) FILTER (WHERE is_pr_merged) AS BIGINT) AS pr_merged_difference,
        CAST(count(*) FILTER (WHERE is_issue_opened) AS BIGINT) AS issue_opened_difference,
        CAST(count(*) FILTER (WHERE is_issue_closed) AS BIGINT) AS issue_closed_difference,
        CAST(count(*) FILTER (WHERE is_star_event) AS BIGINT) AS star_difference,
        CAST(1 AS BIGINT) AS grain_difference
    FROM {{ ref('stg_github_events') }}
    GROUP BY event_date, repo_id, actor_id

    UNION ALL

    SELECT
        event_date,
        repo_id,
        actor_id,
        -CAST(total_events AS BIGINT),
        -CAST(bot_events AS BIGINT),
        -CAST(prs_opened AS BIGINT),
        -CAST(prs_merged AS BIGINT),
        -CAST(issues_opened AS BIGINT),
        -CAST(issue_closure_events AS BIGINT),
        -CAST(star_events AS BIGINT),
        CAST(-1 AS BIGINT)
    FROM {{ ref('mart_contributor_daily') }}
    WHERE {{ is_affected() }}

)

SELECT
    event_date,
    repo_id,
    actor_id,
    sum(event_difference) AS unmatched_events,
    sum(bot_difference) AS unmatched_bot_events,
    sum(pr_opened_difference) AS unmatched_pr_opened,
    sum(pr_merged_difference) AS unmatched_pr_merged,
    sum(issue_opened_difference) AS unmatched_issue_opened,
    sum(issue_closed_difference) AS unmatched_issue_closed,
    sum(star_difference) AS unmatched_star_events,
    sum(grain_difference) AS unmatched_grain
FROM combined
GROUP BY event_date, repo_id, actor_id
HAVING
    sum(event_difference) != 0
    OR sum(bot_difference) != 0
    OR sum(pr_opened_difference) != 0
    OR sum(pr_merged_difference) != 0
    OR sum(issue_opened_difference) != 0
    OR sum(issue_closed_difference) != 0
    OR sum(star_difference) != 0
    OR sum(grain_difference) != 0

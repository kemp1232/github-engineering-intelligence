
SELECT
    count() AS total_events,

    uniqExact(event_id) AS unique_events,

    count() - uniqExact(event_id)
        AS duplicate_events,

    countIf(is_detected_bot)
        AS bot_events,

    countIf(NOT is_detected_bot)
        AS other_events,

    countIf(is_missing_actor_login)
        AS missing_actor_logins,

    countIf(is_star_event)
        AS star_events,

    countIf(is_fork_event)
        AS fork_events,

    countIf(is_push_event)
        AS push_events,

    countIf(is_pr_opened)
        AS prs_opened,

    countIf(is_pr_merged)
        AS prs_merged,

    countIf(is_pr_closed)
        AS pr_closed_events,

    countIf(is_issue_opened)
        AS issues_opened,

    countIf(is_issue_closed)
        AS issue_closure_events

FROM github_analytics_gold.stg_github_events;


-- Verify physical materialization type

SELECT
    database,
    name,
    engine

FROM system.tables

WHERE database = 'github_analytics_gold'
    AND name = 'stg_github_events';

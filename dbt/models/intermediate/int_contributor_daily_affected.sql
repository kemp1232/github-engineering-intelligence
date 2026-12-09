-- mart_contributor_daily rows recomputed from Silver for the affected dates
-- (ported from mart_contributor_daily.sql at 70c251c).

WITH contributor_daily AS (

    SELECT
        event_date,
        repo_id,
        actor_id,
        first(repo_name ORDER BY event_at DESC, event_id DESC) AS repository,
        first(actor_login ORDER BY event_at DESC, event_id DESC) AS actor,
        count(*) AS total_events,
        count(*) FILTER (WHERE is_detected_bot) AS bot_events,
        count(*) FILTER (WHERE NOT is_detected_bot) AS other_events,
        count(*) FILTER (WHERE is_pr_opened) AS prs_opened,
        count(*) FILTER (WHERE is_pr_merged) AS prs_merged,
        count(*) FILTER (WHERE is_pr_closed) AS pr_closed_events,
        count(*) FILTER (WHERE is_pr_reopened) AS pr_reopened_events,
        count(*) FILTER (WHERE is_issue_opened) AS issues_opened,
        count(*) FILTER (WHERE is_issue_closed) AS issue_closure_events,
        count(*) FILTER (WHERE is_issue_reopened) AS issue_reopened_events,
        count(*) FILTER (WHERE is_issue_comment) AS issue_comments,
        count(*) FILTER (WHERE is_pr_review) AS pr_review_events,
        count(*) FILTER (WHERE is_pr_review_comment) AS pr_review_comments,
        count(*) FILTER (WHERE is_star_event) AS star_events,
        count(*) FILTER (WHERE is_fork_event) AS fork_events,
        count(*) FILTER (WHERE is_push_event) AS push_events,
        count(*) FILTER (WHERE is_release_event) AS release_events,
        count(*) FILTER (WHERE is_contribution_event) AS contribution_events,
        count(*) FILTER (WHERE is_contribution_event AND is_detected_bot)
            AS bot_contribution_events,
        count(*) FILTER (WHERE is_qualifying_contribution) AS qualifying_contribution_events,
        min(event_at) AS first_observed_event,
        max(event_at) AS last_observed_event

    FROM {{ ref('stg_github_events') }}

    GROUP BY
        event_date,
        repo_id,
        actor_id

)

SELECT
    *,
    CASE
        WHEN bot_events = total_events THEN 'bot'
        WHEN bot_events = 0 THEN 'other'
        ELSE 'mixed'
    END AS actor_classification

FROM contributor_daily

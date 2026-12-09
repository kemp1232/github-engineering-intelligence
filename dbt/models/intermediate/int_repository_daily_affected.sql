-- mart_repository_daily rows recomputed from Silver for the affected dates
-- (ported from mart_repository_daily.sql at 70c251c; argMax -> ordered first()).

SELECT
    event_date,
    repo_id,
    first(repo_name ORDER BY event_at DESC, event_id DESC) AS repository,
    count(*) AS total_events,
    count(DISTINCT actor_id) AS active_actors,
    count(DISTINCT actor_id) FILTER (WHERE NOT is_detected_bot) AS active_other_actors,
    count(DISTINCT actor_id) FILTER (WHERE is_detected_bot) AS active_bot_actors,
    count(*) FILTER (WHERE is_detected_bot) AS bot_events,
    count(*) FILTER (WHERE NOT is_detected_bot) AS other_events,
    count(*) FILTER (WHERE is_star_event) AS star_events,
    count(*) FILTER (WHERE is_fork_event) AS fork_events,
    count(*) FILTER (WHERE is_push_event) AS push_events,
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
    count(*) FILTER (WHERE is_release_event) AS release_events,
    min(event_at) AS first_observed_event,
    max(event_at) AS last_observed_event,
    round(
        CAST(count(*) FILTER (WHERE is_detected_bot) AS DOUBLE) * 100
        / nullif(count(*), 0),
        2
    ) AS bot_activity_pct

FROM {{ ref('stg_github_events') }}

GROUP BY
    event_date,
    repo_id


-- Contributor daily activity
-- Grain: repository + actor + UTC date

WITH contributor_daily_activity AS (
    SELECT
        event_date,
        repo_id,
        actor_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        argMax(
            actor_login,
            tuple(event_at, event_id)
        ) AS actor,

        count() AS total_events,

        countIf(
            endsWith(
                lower(ifNull(actor_login, '')),
                '[bot]'
            )
        ) AS bot_events,

        total_events - bot_events AS other_events,

        countIf(
            event_type = 'PullRequestEvent'
            AND action = 'opened'
        ) AS prs_opened,

        countIf(
            event_type = 'PullRequestEvent'
            AND action = 'merged'
        ) AS prs_merged,

        countIf(
            event_type = 'IssuesEvent'
            AND action = 'opened'
        ) AS issues_opened,

        countIf(
            event_type = 'IssuesEvent'
            AND action = 'closed'
        ) AS issue_closure_events,

        countIf(
            event_type = 'IssueCommentEvent'
        ) AS issue_comments,

        countIf(
            event_type = 'PullRequestReviewEvent'
        ) AS pr_review_events,

        countIf(
            event_type = 'PullRequestReviewCommentEvent'
        ) AS pr_review_comments,

        countIf(
            event_type = 'WatchEvent'
            AND action = 'started'
        ) AS star_events,

        countIf(
            event_type = 'ForkEvent'
        ) AS fork_events,

        min(event_at) AS first_observed_event,

        max(event_at) AS last_observed_event

    FROM github_analytics.github_events

    GROUP BY
        event_date,
        repo_id,
        actor_id
)

SELECT
    *,

    multiIf(
        bot_events = total_events, 'bot',
        bot_events = 0, 'other',
        'mixed'
    ) AS actor_classification

FROM contributor_daily_activity

ORDER BY total_events DESC

LIMIT 20;

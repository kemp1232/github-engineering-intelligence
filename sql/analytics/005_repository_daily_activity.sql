
-- Repository daily activity model
-- Grain: one row per repository per UTC date

WITH repository_daily_activity AS (
    SELECT
        event_date,
        repo_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        count() AS total_events,

        uniqExact(actor_id) AS active_actors,

        uniqExactIf(
            actor_id,
            NOT endsWith(
                lower(ifNull(actor_login, '')),
                '[bot]'
            )
        ) AS active_other_actors,

        uniqExactIf(
            actor_id,
            endsWith(
                lower(ifNull(actor_login, '')),
                '[bot]'
            )
        ) AS active_bot_actors,

        countIf(
            endsWith(
                lower(ifNull(actor_login, '')),
                '[bot]'
            )
        ) AS bot_events,

        total_events - bot_events AS other_events,

        countIf(
            event_type = 'WatchEvent'
            AND action = 'started'
        ) AS star_events,

        countIf(
            event_type = 'ForkEvent'
        ) AS fork_events,

        countIf(
            event_type = 'PullRequestEvent'
            AND action = 'opened'
        ) AS prs_opened,

        countIf(
            event_type = 'PullRequestEvent'
            AND action = 'merged'
        ) AS prs_merged,

        countIf(
            event_type = 'PullRequestEvent'
            AND action = 'closed'
        ) AS pr_closed_events,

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
            event_type = 'ReleaseEvent'
        ) AS release_events,

        min(event_at) AS first_observed_event,

        max(event_at) AS last_observed_event

    FROM github_analytics.github_events

    GROUP BY
        event_date,
        repo_id
)

SELECT
    *,
    round(
        bot_events * 100.0
        / nullIf(total_events, 0),
        2
    ) AS bot_activity_pct

FROM repository_daily_activity

ORDER BY total_events DESC

LIMIT 15;

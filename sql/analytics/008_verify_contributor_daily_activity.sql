
WITH contributor_daily_activity AS (
    SELECT
        event_date,
        repo_id,
        actor_id,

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
            event_type = 'WatchEvent'
            AND action = 'started'
        ) AS star_events

    FROM github_analytics.github_events

    GROUP BY
        event_date,
        repo_id,
        actor_id
)

SELECT
    count() AS gold_rows,

    uniqExact(
        tuple(
            d.event_date,
            d.repo_id,
            d.actor_id
        )
    ) AS unique_grain,

    gold_rows - unique_grain AS duplicate_grain,

    uniqExact(d.repo_id) AS unique_repositories,

    uniqExact(d.actor_id) AS unique_actors,

    sum(d.total_events) AS summed_total_events,

    sum(d.bot_events) AS summed_bot_events,

    sum(d.other_events) AS summed_other_events,

    sum(d.prs_opened) AS summed_prs_opened,

    sum(d.prs_merged) AS summed_prs_merged,

    sum(d.issues_opened) AS summed_issues_opened,

    sum(d.issue_closure_events)
        AS summed_issue_closure_events,

    sum(d.star_events) AS summed_star_events,

    countIf(
        d.total_events != d.bot_events + d.other_events
    ) AS invalid_activity_breakdowns

FROM contributor_daily_activity AS d;

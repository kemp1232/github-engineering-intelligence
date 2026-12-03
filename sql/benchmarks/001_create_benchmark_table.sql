
CREATE TABLE IF NOT EXISTS
    github_analytics.benchmark_repository_daily
(
    event_date Date,
    repo_id Int64,
    repository String,

    total_events UInt64,
    bot_events UInt64,
    other_events UInt64,

    star_events UInt64,
    fork_events UInt64,

    prs_opened UInt64,
    prs_merged UInt64,

    issues_opened UInt64,
    issue_closure_events UInt64
)
ENGINE = MergeTree
PARTITION BY event_date
ORDER BY (repo_id, event_date);


TRUNCATE TABLE
    github_analytics.benchmark_repository_daily;


INSERT INTO
    github_analytics.benchmark_repository_daily

SELECT
    event_date,
    repo_id,

    argMax(
        repo_name,
        tuple(event_at, event_id)
    ) AS repository,

    count() AS total_events,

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
        event_type = 'IssuesEvent'
        AND action = 'opened'
    ) AS issues_opened,

    countIf(
        event_type = 'IssuesEvent'
        AND action = 'closed'
    ) AS issue_closure_events

FROM github_analytics.github_events

GROUP BY
    event_date,
    repo_id;

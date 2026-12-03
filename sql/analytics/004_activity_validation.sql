
-- 1. Verify WatchEvent actions

SELECT
    action,
    count() AS total_events,
    uniqExact(repo_id) AS repositories,
    uniqExact(actor_id) AS unique_actors
FROM github_analytics.github_events
WHERE event_type = 'WatchEvent'
GROUP BY action
ORDER BY total_events DESC;


-- 2. Check repeated star activity
-- A user may generate more than one observed star event.

WITH star_activity AS (
    SELECT
        repo_id,
        actor_id,
        count() AS star_events
    FROM github_analytics.github_events
    WHERE event_type = 'WatchEvent'
        AND action = 'started'
    GROUP BY
        repo_id,
        actor_id
)

SELECT
    count() AS unique_actor_repository_pairs,
    sum(star_events) AS total_star_events,
    countIf(star_events > 1) AS repeated_pairs,
    sum(star_events - 1) AS repeated_events
FROM star_activity;


-- 3. Profile observable bot accounts
-- Login suffix is a heuristic, not definitive identification.

SELECT
    count() AS total_events,

    countIf(
        endsWith(
            lower(ifNull(actor_login, '')),
            '[bot]'
        )
    ) AS detected_bot_events,

    uniqExact(actor_id) AS unique_actors,

    uniqExactIf(
        actor_id,
        endsWith(
            lower(ifNull(actor_login, '')),
            '[bot]'
        )
    ) AS detected_bot_actors,

    round(
        detected_bot_events * 100.0
        / nullIf(total_events, 0),
        2
    ) AS detected_bot_event_pct

FROM github_analytics.github_events;


-- 4. Most active detected bots

SELECT
    actor_id,
    argMax(actor_login, event_at) AS actor,
    count() AS total_events,
    uniqExact(repo_id) AS repositories
FROM github_analytics.github_events
WHERE endsWith(
    lower(ifNull(actor_login, '')),
    '[bot]'
)
GROUP BY actor_id
ORDER BY total_events DESC
LIMIT 15;


-- 5. Bot activity by event type

SELECT
    event_type,
    count() AS total_events,

    countIf(
        endsWith(
            lower(ifNull(actor_login, '')),
            '[bot]'
        )
    ) AS detected_bot_events,

    round(
        detected_bot_events * 100.0
        / nullIf(total_events, 0),
        2
    ) AS detected_bot_pct

FROM github_analytics.github_events

GROUP BY event_type
ORDER BY total_events DESC;


-- 6. Most starred repositories
-- Observed acquisitions, not total GitHub stars.

SELECT
    repo_id,
    argMax(repo_name, event_at) AS repository,
    count() AS observed_star_events,
    uniqExact(actor_id) AS unique_starring_actors
FROM github_analytics.github_events
WHERE event_type = 'WatchEvent'
    AND action = 'started'
GROUP BY repo_id
ORDER BY observed_star_events DESC
LIMIT 15;


-- 7. Repository activity breakdown

SELECT
    repo_id,
    argMax(repo_name, event_at) AS repository,

    count() AS total_events,

    uniqExact(actor_id) AS unique_actors,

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
    ) AS star_events,

    countIf(
        event_type = 'ForkEvent'
    ) AS fork_events,

    countIf(
        event_type = 'PullRequestReviewEvent'
    ) AS pr_review_events,

    countIf(
        endsWith(
            lower(ifNull(actor_login, '')),
            '[bot]'
        )
    ) AS detected_bot_events

FROM github_analytics.github_events

GROUP BY repo_id

ORDER BY total_events DESC
LIMIT 15;


-- 8. Actor metadata completeness

SELECT
    count() AS total_events,
    count(actor_login) AS has_actor_login,

    countIf(
        actor_login IS NULL
        OR actor_login = ''
    ) AS missing_actor_login,

    uniqExact(actor_id) AS unique_actors

FROM github_analytics.github_events;

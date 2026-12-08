-- Profile qualifying contribution events
SELECT
    e.event_type,
    count() AS total_events,
    countIf(e.is_detected_bot) AS bot_events,
    countIf(NOT e.is_detected_bot) AS other_events,
    uniqExactIf(
        e.actor_id,
        NOT e.is_detected_bot
    ) AS distinct_other_actors
FROM github_analytics_gold.stg_github_events AS e
WHERE e.event_type IN (
    'PushEvent',
    'PullRequestEvent',
    'PullRequestReviewEvent',
    'PullRequestReviewCommentEvent',
    'IssuesEvent',
    'IssueCommentEvent',
    'ReleaseEvent'
)
GROUP BY e.event_type
ORDER BY total_events DESC;


-- Overall contributor activity
SELECT
    count() AS contribution_events,
    uniqExact(e.actor_id) AS active_contributors,
    uniqExact(e.repo_id) AS active_repositories,
    round(
        count() * 1.0
        / nullIf(uniqExact(e.actor_id), 0),
        2
    ) AS avg_contributions_per_actor
FROM github_analytics_gold.stg_github_events AS e
WHERE NOT e.is_detected_bot
    AND e.event_type IN (
        'PushEvent',
        'PullRequestEvent',
        'PullRequestReviewEvent',
        'PullRequestReviewCommentEvent',
        'IssuesEvent',
        'IssueCommentEvent',
        'ReleaseEvent'
    );


-- Top 20 repositories by active contributors
SELECT
    e.repo_id,
    argMax(
        e.repo_name,
        tuple(e.event_at, e.event_id)
    ) AS repository,
    uniqExact(e.actor_id) AS active_contributors,
    count() AS contribution_events
FROM github_analytics_gold.stg_github_events AS e
WHERE NOT e.is_detected_bot
    AND e.event_type IN (
        'PushEvent',
        'PullRequestEvent',
        'PullRequestReviewEvent',
        'PullRequestReviewCommentEvent',
        'IssuesEvent',
        'IssueCommentEvent',
        'ReleaseEvent'
    )
GROUP BY e.repo_id
ORDER BY active_contributors DESC, e.repo_id
LIMIT 20;
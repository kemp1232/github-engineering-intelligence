-- Overall contributor data profile
SELECT
    count() AS total_rows,
    uniqExact(c.actor_id) AS distinct_actors,
    uniqExact(c.repo_id) AS distinct_repositories,
    sum(c.total_events) AS total_events,
    sum(c.bot_events) AS bot_events,
    sum(c.other_events) AS other_events,
    min(c.event_date) AS earliest_date,
    max(c.event_date) AS latest_date
FROM github_analytics_gold.mart_contributor_daily AS c;


-- Actor classification across the entire dataset
WITH actor_summary AS (
    SELECT
        c.actor_id,
        sum(c.total_events) AS total_events,
        sum(c.bot_events) AS bot_events
    FROM github_analytics_gold.mart_contributor_daily AS c
    GROUP BY c.actor_id
),
classified AS (
    SELECT
        *,
        multiIf(
            bot_events = total_events, 'bot',
            bot_events = 0, 'other',
            'mixed'
        ) AS classification
    FROM actor_summary
)
SELECT
    classification,
    count() AS distinct_actors,
    sum(total_events) AS events
FROM classified
GROUP BY classification
ORDER BY distinct_actors DESC;


-- Daily contributor activity
SELECT
    c.event_date,
    uniqExact(c.actor_id) AS active_actors,
    uniqExact(c.repo_id) AS active_repositories,
    sum(c.total_events) AS total_events
FROM github_analytics_gold.mart_contributor_daily AS c
GROUP BY c.event_date
ORDER BY c.event_date;


-- Top 20 most active actors
SELECT
    c.actor_id,
    argMax(
        tuple(c.actor),
        tuple(c.last_observed_event, c.repository)
    ).1 AS actor_name,
    uniqExact(c.repo_id) AS repositories,
    sum(c.total_events) AS total_events,
    sum(c.bot_events) AS bot_events,
    round(
        sum(c.bot_events) * 100.0
        / nullIf(sum(c.total_events), 0),
        2
    ) AS bot_activity_pct
FROM github_analytics_gold.mart_contributor_daily AS c
GROUP BY c.actor_id
ORDER BY total_events DESC, c.actor_id
LIMIT 20;
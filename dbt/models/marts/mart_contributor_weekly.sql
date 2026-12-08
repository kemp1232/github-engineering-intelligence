{{
    config(
        materialized='table',
        engine='MergeTree()',
        order_by=['repo_id', 'week_start', 'actor_id'],
        partition_by=['week_start']
    )
}}

SELECT
    toMonday(c.event_date) AS week_start,

    c.repo_id,

    c.actor_id,

    argMax(
        c.repository,
        tuple(c.last_observed_event, c.repository)
    ) AS repository,

    argMax(
        tuple(c.actor),
        tuple(c.last_observed_event, c.repository)
    ).1 AS actor,

    sum(c.total_events) AS total_events,

    sum(c.contribution_events) AS contribution_events,

    sum(c.bot_contribution_events)
        AS bot_contribution_events,

    sum(c.qualifying_contribution_events)
        AS qualifying_contribution_events,

    uniqExactIf(
        c.event_date,
        c.qualifying_contribution_events > 0
    ) AS active_contribution_days,

    min(c.first_observed_event) AS first_observed_event,

    max(c.last_observed_event) AS last_observed_event

FROM {{ ref('mart_contributor_daily') }} AS c

GROUP BY
    week_start,
    c.repo_id,
    c.actor_id

HAVING sum(c.qualifying_contribution_events) > 0
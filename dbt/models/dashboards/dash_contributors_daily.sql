-- Grain: UTC date inside the dashboard window (distinct actors across all repositories).

SELECT
    c.event_date AS date,
    count(DISTINCT c.actor_id) FILTER (WHERE c.qualifying_contribution_events > 0)
        AS qualifying_contributors,
    count(DISTINCT c.actor_id) FILTER (WHERE c.bot_events > 0) AS bot_actors,
    CAST(sum(c.qualifying_contribution_events) AS BIGINT) AS qualifying_contribution_events

FROM {{ ref('mart_contributor_daily') }} AS c
CROSS JOIN {{ ref('int_data_window') }} AS w

WHERE c.event_date BETWEEN w.window_start AND w.data_end

GROUP BY c.event_date

-- Top actors by qualifying (non-bot) contribution events inside the dashboard window.

{% set limit = var('dashboard')['top_contributors'] %}

SELECT
    c.actor_id,
    first(c.actor ORDER BY c.event_date DESC, c.last_observed_event DESC) AS actor,
    CAST(sum(c.qualifying_contribution_events) AS BIGINT) AS qualifying_contribution_events,
    count(DISTINCT c.event_date) AS active_days,
    count(DISTINCT c.repo_id) AS repositories

FROM {{ ref('mart_contributor_daily') }} AS c
CROSS JOIN {{ ref('int_data_window') }} AS w

WHERE c.event_date BETWEEN w.window_start AND w.data_end
    AND c.qualifying_contribution_events > 0

GROUP BY c.actor_id

ORDER BY
    qualifying_contribution_events DESC,
    c.actor_id

LIMIT {{ limit }}

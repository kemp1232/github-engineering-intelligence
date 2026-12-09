-- Grain: week (Monday), repository and actor. Derived from the exact contributor daily
-- grain (no reconstruction from non-additive aggregates). Ported from 70c251c.

SELECT
    {{ week_of('c.event_date') }} AS week_start,
    c.repo_id,
    c.actor_id,
    first(c.repository ORDER BY c.last_observed_event DESC, c.repository DESC) AS repository,
    first(c.actor ORDER BY c.last_observed_event DESC, c.repository DESC) AS actor,
    CAST(sum(c.total_events) AS BIGINT) AS total_events,
    CAST(sum(c.contribution_events) AS BIGINT) AS contribution_events,
    CAST(sum(c.bot_contribution_events) AS BIGINT) AS bot_contribution_events,
    CAST(sum(c.qualifying_contribution_events) AS BIGINT) AS qualifying_contribution_events,
    count(DISTINCT c.event_date) FILTER (WHERE c.qualifying_contribution_events > 0)
        AS active_contribution_days,
    min(c.first_observed_event) AS first_observed_event,
    max(c.last_observed_event) AS last_observed_event

FROM {{ ref('mart_contributor_daily') }} AS c

GROUP BY
    week_start,
    c.repo_id,
    c.actor_id

HAVING sum(c.qualifying_contribution_events) > 0

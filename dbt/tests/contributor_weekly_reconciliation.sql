WITH reconciliation AS (

    SELECT
        toMonday(c.event_date) AS week_start,
        c.repo_id,
        c.actor_id,

        toInt64(
            sum(c.qualifying_contribution_events)
        ) AS event_difference

    FROM {{ ref('mart_contributor_daily') }} AS c

    GROUP BY
        week_start,
        c.repo_id,
        c.actor_id

    HAVING sum(c.qualifying_contribution_events) > 0

    UNION ALL

    SELECT
        w.week_start,
        w.repo_id,
        w.actor_id,

        -toInt64(
            w.qualifying_contribution_events
        ) AS event_difference

    FROM {{ ref('mart_contributor_weekly') }} AS w
)

SELECT
    week_start,
    repo_id,
    actor_id,
    sum(event_difference) AS difference
FROM reconciliation
GROUP BY
    week_start,
    repo_id,
    actor_id
HAVING sum(event_difference) != 0
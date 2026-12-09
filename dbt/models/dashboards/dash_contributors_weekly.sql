-- Grain: week. Platform-wide contributor retention: an actor is active in a week when it
-- has at least one qualifying contribution in any repository. Retention and growth are
-- NULL unless the week and the previous week both have complete verified coverage.

WITH actor_weeks AS (

    SELECT DISTINCT week_start, actor_id
    FROM {{ ref('mart_contributor_weekly') }}

),

observed_weeks AS (

    SELECT DISTINCT {{ week_of('d.event_date') }} AS week_start
    FROM {{ ref('mart_repository_daily') }} AS d
    CROSS JOIN {{ ref('int_data_window') }} AS w
    WHERE d.event_date BETWEEN w.window_start AND w.data_end

),

counts AS (

    SELECT
        o.week_start,
        (SELECT count(*) FROM actor_weeks a WHERE a.week_start = o.week_start)
            AS active_contributors,
        (SELECT count(*) FROM actor_weeks p WHERE p.week_start = CAST(o.week_start - 7 AS DATE))
            AS previous_contributors,
        (
            SELECT count(*)
            FROM actor_weeks a
            INNER JOIN actor_weeks p
                ON a.actor_id = p.actor_id
                AND p.week_start = CAST(a.week_start - 7 AS DATE)
            WHERE a.week_start = o.week_start
        ) AS retained_contributors
    FROM observed_weeks AS o

),

coverage AS (

    SELECT
        c.week_start,
        coalesce(cur.verified_coverage_status, 'missing') AS coverage_status,
        coalesce(cur.is_complete, false) AND coalesce(prev.is_complete, false)
            AS has_complete_coverage
    FROM counts AS c
    LEFT JOIN {{ ref('mart_weekly_coverage') }} AS cur
        ON c.week_start = cur.week_start
    LEFT JOIN {{ ref('mart_weekly_coverage') }} AS prev
        ON CAST(c.week_start - 7 AS DATE) = prev.week_start

)

SELECT
    c.week_start,
    v.coverage_status,
    c.active_contributors,
    c.previous_contributors,
    c.retained_contributors,
    CASE WHEN v.has_complete_coverage AND c.previous_contributors > 0 THEN
        round(CAST(c.retained_contributors AS DOUBLE) * 100 / c.previous_contributors, 2)
    END AS retention_pct,
    CASE WHEN v.has_complete_coverage AND c.previous_contributors > 0 THEN
        round(
            CAST(c.active_contributors - c.previous_contributors AS DOUBLE) * 100
            / c.previous_contributors,
            2
        )
    END AS growth_pct,
    CASE
        WHEN NOT v.has_complete_coverage THEN 'insufficient_coverage'
        WHEN c.previous_contributors = 0 THEN 'no_previous_contributors'
        ELSE 'coverage_eligible'
    END AS reporting_status

FROM counts AS c
INNER JOIN coverage AS v
    ON c.week_start = v.week_start

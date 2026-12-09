-- Grain: technology category, totals over the dashboard window.

WITH w AS (

    SELECT window_start, data_end FROM {{ ref('int_data_window') }}

),

activity AS (

    SELECT
        c.category,
        count(DISTINCT d.repo_id) AS repositories,
        CAST(sum(d.total_events) AS BIGINT) AS events
    FROM {{ ref('mart_repository_daily') }} AS d
    CROSS JOIN w
    INNER JOIN {{ ref('int_repository_category') }} AS c
        ON d.repo_id = c.repo_id
    WHERE d.event_date BETWEEN w.window_start AND w.data_end
    GROUP BY c.category

),

contributors AS (

    SELECT
        c.category,
        count(DISTINCT a.actor_id) AS contributors
    FROM {{ ref('mart_contributor_daily') }} AS a
    CROSS JOIN w
    INNER JOIN {{ ref('int_repository_category') }} AS c
        ON a.repo_id = c.repo_id
    WHERE a.event_date BETWEEN w.window_start AND w.data_end
        AND a.qualifying_contribution_events > 0
    GROUP BY c.category

)

SELECT
    a.category,
    a.repositories,
    a.events,
    coalesce(k.contributors, 0) AS contributors,
    round(CAST(a.events AS DOUBLE) * 100 / nullif(sum(a.events) OVER (), 0), 2) AS share_pct

FROM activity AS a
LEFT JOIN contributors AS k
    ON a.category = k.category

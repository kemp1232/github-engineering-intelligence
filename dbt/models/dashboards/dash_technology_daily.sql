-- Grain: UTC date and technology category inside the dashboard window.

SELECT
    d.event_date AS date,
    c.category,
    CAST(sum(d.total_events) AS BIGINT) AS events,
    count(DISTINCT d.repo_id) AS active_repositories

FROM {{ ref('mart_repository_daily') }} AS d
CROSS JOIN {{ ref('int_data_window') }} AS w
INNER JOIN {{ ref('int_repository_category') }} AS c
    ON d.repo_id = c.repo_id

WHERE d.event_date BETWEEN w.window_start AND w.data_end

GROUP BY
    d.event_date,
    c.category

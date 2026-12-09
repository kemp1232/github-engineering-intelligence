-- Repository index: bounded top-N repositories by events in the dashboard window.
-- shard = repo_id mod repo_shards (detail shards in the snapshot).

{% set d = var('dashboard') %}

SELECT
    r.repo_id,
    c.repository,
    c.owner,
    c.category,
    CAST(sum(r.total_events) AS BIGINT) AS total_events,
    count(DISTINCT r.event_date) AS active_days,
    max(r.event_date) AS last_active_date,
    CAST(r.repo_id % {{ d['repo_shards'] }} AS INTEGER) AS shard

FROM {{ ref('mart_repository_daily') }} AS r
CROSS JOIN {{ ref('int_data_window') }} AS w
INNER JOIN {{ ref('int_repository_category') }} AS c
    ON r.repo_id = c.repo_id

WHERE r.event_date BETWEEN w.window_start AND w.data_end

GROUP BY
    r.repo_id,
    c.repository,
    c.owner,
    c.category

ORDER BY
    total_events DESC,
    r.repo_id

LIMIT {{ d['repo_index_top_n'] }}

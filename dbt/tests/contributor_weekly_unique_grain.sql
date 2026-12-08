SELECT
    week_start,
    repo_id,
    actor_id,
    count() AS row_count
FROM {{ ref('mart_contributor_weekly') }}
GROUP BY
    week_start,
    repo_id,
    actor_id
HAVING count() > 1

SELECT
    event_date,
    repo_id,
    actor_id,
    count() AS duplicate_count

FROM {{ ref('mart_contributor_daily') }}

GROUP BY
    event_date,
    repo_id,
    actor_id

HAVING count() > 1

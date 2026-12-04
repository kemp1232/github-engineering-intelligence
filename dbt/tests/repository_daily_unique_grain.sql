SELECT
    event_date,
    repo_id,
    count() AS duplicate_count

FROM {{ ref('mart_repository_daily') }}

GROUP BY
    event_date,
    repo_id

HAVING count() > 1
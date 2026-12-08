SELECT
    week_start,
    repo_id,
    count() AS row_count
FROM {{ ref('mart_contributor_retention') }}
GROUP BY
    week_start,
    repo_id
HAVING count() > 1

SELECT
    repo_id,
    pr_id,
    count() AS duplicate_count

FROM {{ ref('mart_pr_lifecycle') }}

GROUP BY
    repo_id,
    pr_id

HAVING count() > 1

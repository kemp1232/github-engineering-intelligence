
SELECT
    repo_id,
    issue_id,
    count() AS duplicate_count

FROM {{ ref('mart_issue_lifecycle') }}

GROUP BY
    repo_id,
    issue_id

HAVING count() > 1

-- Each repository has exactly one category and it is either a configured category or
-- 'other'.
SELECT c.repo_id, c.category
FROM {{ ref('int_repository_category') }} AS c
WHERE c.category != 'other'
    AND c.category NOT IN (SELECT DISTINCT category FROM {{ source('inputs', 'technology_rules') }})

UNION ALL

SELECT repo_id, NULL
FROM {{ ref('int_repository_category') }}
GROUP BY repo_id
HAVING count(*) != 1

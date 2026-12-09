{% set d = var('dashboard') %}
SELECT 'too_many_rows' AS problem, count(*) AS observed
FROM {{ ref('dash_repo_index') }}
HAVING count(*) > {{ d['repo_index_top_n'] }}

UNION ALL

SELECT 'invalid_shard', CAST(shard AS BIGINT)
FROM {{ ref('dash_repo_index') }}
WHERE shard < 0 OR shard >= {{ d['repo_shards'] }} OR shard != repo_id % {{ d['repo_shards'] }}

UNION ALL

SELECT 'top_contributors_bound', count(*)
FROM {{ ref('dash_top_contributors') }}
HAVING count(*) > {{ d['top_contributors'] }}

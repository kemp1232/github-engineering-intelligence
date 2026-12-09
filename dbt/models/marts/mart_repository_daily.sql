-- Grain: repository and UTC date. Persisted state for unaffected dates plus the affected
-- dates recomputed from Silver (replaces ClickHouse insert_overwrite partitions).

{% set cols = state_columns('repository_daily') %}

SELECT {{ cols | join(', ') }}
FROM {{ source('inputs', 'state_repository_daily') }}
WHERE {{ not_affected() }}

UNION ALL

SELECT {{ cols | join(', ') }}
FROM {{ ref('int_repository_daily_affected') }}

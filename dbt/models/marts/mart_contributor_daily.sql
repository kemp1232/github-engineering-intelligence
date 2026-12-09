-- Grain: repository, actor and UTC date. Persisted state for unaffected dates plus the
-- affected dates recomputed from Silver.

{% set cols = state_columns('contributor_daily') %}

SELECT {{ cols | join(', ') }}
FROM {{ source('inputs', 'state_contributor_daily') }}
WHERE {{ not_affected() }}

UNION ALL

SELECT {{ cols | join(', ') }}
FROM {{ ref('int_contributor_daily_affected') }}

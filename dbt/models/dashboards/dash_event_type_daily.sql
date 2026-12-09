-- Grain: UTC date and event type. Persisted Gold state (like the daily marts) so the
-- overview can show every observed event type without rescanning Silver.

{% set cols = state_columns('event_type_daily') %}

SELECT {{ cols | join(', ') }}
FROM {{ source('inputs', 'state_event_type_daily') }}
WHERE {{ not_affected() }}

UNION ALL

SELECT {{ cols | join(', ') }}
FROM {{ ref('int_event_type_daily_affected') }}

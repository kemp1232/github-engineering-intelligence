-- Full-history PR / Issue lifecycle events: persisted state for unaffected dates plus the
-- PullRequestEvent / IssuesEvent rows of the affected dates. Entities (repo + PR or issue)
-- whose last event is older than data_end - lifecycle_lookback_days are dropped (plan C14);
-- events without an entity id are kept while their own date is inside the lookback.

{% set cols = state_columns('lifecycle_events') %}

WITH combined AS (

    SELECT {{ cols | join(', ') }}
    FROM {{ source('inputs', 'state_lifecycle_events') }}
    WHERE {{ not_affected() }}

    UNION ALL

    SELECT {{ cols | join(', ') }}
    FROM {{ ref('stg_github_events') }}
    WHERE event_type IN ('PullRequestEvent', 'IssuesEvent')

),

keyed AS (

    SELECT
        *,
        CASE WHEN event_type = 'PullRequestEvent' THEN pr_id ELSE issue_id END AS entity_id
    FROM combined

),

dated AS (

    SELECT
        *,
        CASE
            WHEN entity_id IS NULL THEN event_date
            ELSE max(event_date) OVER (PARTITION BY event_type, repo_id, entity_id)
        END AS entity_last_date
    FROM keyed

)

SELECT
    {{ cols | join(', ') }},
    {{ event_flags() }}

FROM dated
CROSS JOIN {{ ref('int_data_window') }} AS w

WHERE w.lifecycle_cutoff IS NULL
    OR dated.entity_last_date >= w.lifecycle_cutoff

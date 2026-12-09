-- Affected dates come only from Silver: no persisted state row of an affected date may
-- survive in the daily marts, and every unaffected state row is carried over unchanged.
SELECT 'repository_daily_state_leak' AS problem, event_date, repo_id, CAST(NULL AS BIGINT) AS actor_id
FROM (
    SELECT event_date, repo_id FROM {{ ref('mart_repository_daily') }} WHERE {{ is_affected() }}
    EXCEPT ALL
    SELECT event_date, repo_id FROM {{ ref('int_repository_daily_affected') }}
)

UNION ALL

SELECT 'contributor_daily_state_leak', event_date, repo_id, actor_id
FROM (
    SELECT event_date, repo_id, actor_id
    FROM {{ ref('mart_contributor_daily') }} WHERE {{ is_affected() }}
    EXCEPT ALL
    SELECT event_date, repo_id, actor_id FROM {{ ref('int_contributor_daily_affected') }}
)

UNION ALL

SELECT 'repository_daily_state_dropped', event_date, repo_id, NULL
FROM (
    SELECT event_date, repo_id
    FROM {{ source('inputs', 'state_repository_daily') }} WHERE {{ not_affected() }}
    EXCEPT ALL
    SELECT event_date, repo_id FROM {{ ref('mart_repository_daily') }}
)

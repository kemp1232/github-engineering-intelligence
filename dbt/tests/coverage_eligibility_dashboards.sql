-- Training and repository health may only score when enough complete weeks exist.
{% set t = var('training') %}
{% set h = var('health') %}
SELECT 'training' AS model, candidate_id AS subject, status, score
FROM {{ ref('dash_training') }}
WHERE (status = 'ok') != (
        complete_weeks >= {{ t['min_complete_weeks'] }}
        AND qualifying_contributors >= {{ t['min_qualifying_contributors'] }}
        AND qualifying_contribution_events >= {{ t['min_qualifying_contribution_events'] }}
    )
    OR (status = 'insufficient_evidence' AND (score IS NOT NULL OR rank IS NOT NULL))
    OR (status = 'ok' AND (score IS NULL OR rank IS NULL OR score < 0 OR score > 100))

UNION ALL

SELECT 'repository_health', CAST(repo_id AS VARCHAR), status, score
FROM {{ ref('dash_repository_health') }}
WHERE complete_weeks < {{ h['min_complete_weeks'] }} AND status = 'ok'

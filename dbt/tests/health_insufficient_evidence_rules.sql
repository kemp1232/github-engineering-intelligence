{% set h = var('health') %}
SELECT *
FROM {{ ref('dash_repository_health') }}
WHERE (status = 'ok') != (
        complete_weeks >= {{ h['min_complete_weeks'] }}
        AND events >= {{ h['min_events'] }}
        AND prs_opened >= {{ h['min_prs_opened'] }}
    )
    OR (status = 'insufficient_evidence' AND score IS NOT NULL)
    OR (status = 'insufficient_evidence' AND len(reasons) = 0)
    OR (status = 'ok' AND (score IS NULL OR score < 0 OR score > 100))
    OR merge_ratio < 0 OR merge_ratio > 1
    OR issue_closure_ratio < 0 OR issue_closure_ratio > 1
    OR human_share < 0 OR human_share > 1
    OR top_contributor_share < 0 OR top_contributor_share > 1

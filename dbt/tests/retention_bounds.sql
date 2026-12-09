SELECT *
FROM {{ ref('mart_contributor_retention') }}
WHERE coverage_eligible_retention_pct < 0
    OR coverage_eligible_retention_pct > 100
    OR coverage_eligible_growth_pct < -100
    OR retained_contributors < 0
    OR current_contributors < 0
    OR previous_contributors < 0

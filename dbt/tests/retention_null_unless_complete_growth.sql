-- Missing or partial coverage must never produce a retention or growth number.
SELECT 'repository' AS scope, CAST(week_start AS VARCHAR) AS week_start
FROM {{ ref('mart_contributor_retention') }}
WHERE NOT has_complete_coverage
    AND (coverage_eligible_retention_pct IS NOT NULL OR coverage_eligible_growth_pct IS NOT NULL)

UNION ALL

SELECT 'platform', CAST(d.week_start AS VARCHAR)
FROM {{ ref('dash_contributors_weekly') }} AS d
LEFT JOIN {{ ref('mart_weekly_coverage') }} AS cur
    ON d.week_start = cur.week_start
LEFT JOIN {{ ref('mart_weekly_coverage') }} AS prev
    ON CAST(d.week_start - 7 AS DATE) = prev.week_start
WHERE NOT (coalesce(cur.is_complete, false) AND coalesce(prev.is_complete, false))
    AND (d.retention_pct IS NOT NULL OR d.growth_pct IS NOT NULL)

SELECT *
FROM {{ ref('mart_contributor_retention') }}
WHERE previous_contributors != (retained_contributors + not_seen_current_week)
    OR current_contributors != (retained_contributors + not_seen_previous_week)
    OR retained_contributors > previous_contributors
    OR retained_contributors > current_contributors
    OR observed_retention_pct < 0
    OR observed_retention_pct > 100
    OR observed_contributor_growth_pct < -100
    OR previous_week_start != CAST(week_start - 7 AS DATE)
    OR week_start != {{ week_of('week_start') }}
    OR (
        previous_contributors = 0
        AND (observed_retention_pct IS NOT NULL OR observed_contributor_growth_pct IS NOT NULL)
    )
    OR (
        previous_contributors > 0
        AND (observed_retention_pct IS NULL OR observed_contributor_growth_pct IS NULL)
    )

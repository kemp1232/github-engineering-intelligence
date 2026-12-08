SELECT *
FROM {{ ref('mart_contributor_retention') }}

WHERE previous_week_coverage_pct NOT BETWEEN 0 AND 100

    OR current_week_coverage_pct NOT BETWEEN 0 AND 100

    OR has_complete_coverage != (
        previous_week_coverage_pct = 100
        AND current_week_coverage_pct = 100
    )

    OR reporting_status != multiIf(
        NOT has_complete_coverage,
        'insufficient_coverage',

        previous_contributors = 0,
        'no_previous_contributors',

        'coverage_eligible'
    )

    OR (
        NOT has_complete_coverage
        AND (
            coverage_eligible_retention_pct IS NOT NULL
            OR coverage_eligible_growth_pct IS NOT NULL
        )
    )

    OR (
        previous_contributors = 0
        AND (
            coverage_eligible_retention_pct IS NOT NULL
            OR coverage_eligible_growth_pct IS NOT NULL
        )
    )

    OR (
        has_complete_coverage
        AND previous_contributors > 0
        AND (
            observed_retention_pct IS NULL
            OR observed_contributor_growth_pct IS NULL

            OR coverage_eligible_retention_pct IS NULL
            OR coverage_eligible_growth_pct IS NULL

            OR coverage_eligible_retention_pct
                != observed_retention_pct

            OR coverage_eligible_growth_pct
                != observed_contributor_growth_pct
        )
    )
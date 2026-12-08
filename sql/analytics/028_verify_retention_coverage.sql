-- Overall coverage eligibility

SELECT
    count() AS total_rows,

    countIf(r.has_complete_coverage)
        AS complete_coverage_rows,

    countIf(NOT r.has_complete_coverage)
        AS incomplete_coverage_rows,

    countIf(
        r.coverage_eligible_retention_pct IS NOT NULL
    ) AS eligible_retention_rows,

    countIf(
        r.coverage_eligible_growth_pct IS NOT NULL
    ) AS eligible_growth_rows

FROM github_analytics_gold.mart_contributor_retention AS r;


-- Reporting status distribution

SELECT
    r.reporting_status,
    count() AS repository_week_rows

FROM github_analytics_gold.mart_contributor_retention AS r

GROUP BY r.reporting_status

ORDER BY repository_week_rows DESC;


-- Example repository metrics

SELECT
    r.repository,

    r.previous_contributors,
    r.current_contributors,
    r.retained_contributors,

    r.previous_week_coverage_pct,
    r.current_week_coverage_pct,

    r.observed_retention_pct,
    r.observed_contributor_growth_pct,

    r.coverage_eligible_retention_pct,
    r.coverage_eligible_growth_pct,

    r.reporting_status

FROM github_analytics_gold.mart_contributor_retention AS r

WHERE r.previous_contributors >= 5

ORDER BY
    r.retained_contributors DESC,
    r.current_contributors DESC,
    r.repo_id

LIMIT 10;
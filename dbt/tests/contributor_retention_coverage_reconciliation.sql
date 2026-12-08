SELECT
    r.repo_id,
    r.week_start,

    r.previous_week_coverage_pct,
    r.current_week_coverage_pct,

    ifNull(p.verified_loaded_pct, 0.0)
        AS expected_previous_coverage_pct,

    ifNull(c.verified_loaded_pct, 0.0)
        AS expected_current_coverage_pct,

    r.has_complete_coverage,

    (
        ifNull(p.is_complete, 0) = 1
        AND ifNull(c.is_complete, 0) = 1
    ) AS expected_complete_coverage

FROM {{ ref('mart_contributor_retention') }} AS r

LEFT JOIN {{ ref('mart_weekly_coverage') }} AS p
    ON r.previous_week_start = p.week_start

LEFT JOIN {{ ref('mart_weekly_coverage') }} AS c
    ON r.week_start = c.week_start

WHERE
    r.previous_week_coverage_pct
        != expected_previous_coverage_pct

    OR r.current_week_coverage_pct
        != expected_current_coverage_pct

    OR r.has_complete_coverage
        != expected_complete_coverage
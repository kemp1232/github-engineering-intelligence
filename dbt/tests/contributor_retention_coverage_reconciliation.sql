WITH expected AS (

    SELECT
        r.repo_id,
        r.week_start,
        r.previous_week_coverage_pct,
        r.current_week_coverage_pct,
        coalesce(p.verified_loaded_pct, 0.0) AS expected_previous_coverage_pct,
        coalesce(c.verified_loaded_pct, 0.0) AS expected_current_coverage_pct,
        r.has_complete_coverage,
        (coalesce(p.is_complete, false) AND coalesce(c.is_complete, false))
            AS expected_complete_coverage
    FROM {{ ref('mart_contributor_retention') }} AS r
    LEFT JOIN {{ ref('mart_weekly_coverage') }} AS p
        ON r.previous_week_start = p.week_start
    LEFT JOIN {{ ref('mart_weekly_coverage') }} AS c
        ON r.week_start = c.week_start

)

SELECT *
FROM expected
WHERE previous_week_coverage_pct != expected_previous_coverage_pct
    OR current_week_coverage_pct != expected_current_coverage_pct
    OR has_complete_coverage != expected_complete_coverage

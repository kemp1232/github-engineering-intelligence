-- Grain: UTC calendar week. Source is the coverage computed from pipeline metadata for
-- this build (published_at of the legacy table is built_at here, plan C12).

SELECT
    c.week_start,
    c.expected_hours,
    c.ingested_hours,
    c.transformed_hours,
    c.loaded_candidate_hours,
    c.verified_loaded_hours,
    c.expected_hours - c.verified_loaded_hours AS unverified_hours,
    c.coverage_pct AS candidate_coverage_pct,
    c.verified_loaded_pct,
    c.coverage_status AS candidate_coverage_status,
    CASE
        WHEN c.verified_loaded_hours = c.expected_hours THEN 'complete'
        WHEN c.verified_loaded_hours = 0 THEN 'missing'
        ELSE 'partial'
    END AS verified_coverage_status,
    c.verified_loaded_hours = c.expected_hours AS is_complete,
    c.built_at

FROM {{ source('inputs', 'coverage_weeks') }} AS c

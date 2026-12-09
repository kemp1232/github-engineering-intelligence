SELECT *
FROM {{ ref('mart_weekly_coverage') }}
WHERE expected_hours != 168
    OR week_start != {{ week_of('week_start') }}
    OR ingested_hours > expected_hours
    OR transformed_hours > expected_hours
    OR loaded_candidate_hours > ingested_hours
    OR loaded_candidate_hours > transformed_hours
    OR verified_loaded_hours > loaded_candidate_hours
    OR unverified_hours + verified_loaded_hours != expected_hours
    OR verified_loaded_pct < 0
    OR verified_loaded_pct > 100
    OR abs(
        verified_loaded_pct
        - round(CAST(verified_loaded_hours AS DOUBLE) * 100 / nullif(expected_hours, 0), 2)
    ) > 0.000001
    OR is_complete != (verified_loaded_hours = expected_hours)
    OR verified_coverage_status != CASE
        WHEN verified_loaded_hours = expected_hours THEN 'complete'
        WHEN verified_loaded_hours = 0 THEN 'missing'
        ELSE 'partial'
    END

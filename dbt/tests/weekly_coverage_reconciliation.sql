-- Source is the coverage prepared for this build (inputs.coverage_weeks, plan C11).
WITH combined AS (

    SELECT
        week_start,
        CAST(expected_hours AS BIGINT) AS expected_hours,
        CAST(ingested_hours AS BIGINT) AS ingested_hours,
        CAST(transformed_hours AS BIGINT) AS transformed_hours,
        CAST(loaded_candidate_hours AS BIGINT) AS candidate_hours,
        CAST(verified_loaded_hours AS BIGINT) AS verified_hours,
        1 AS row_delta
    FROM {{ source('inputs', 'coverage_weeks') }}

    UNION ALL

    SELECT
        week_start,
        -CAST(expected_hours AS BIGINT),
        -CAST(ingested_hours AS BIGINT),
        -CAST(transformed_hours AS BIGINT),
        -CAST(loaded_candidate_hours AS BIGINT),
        -CAST(verified_loaded_hours AS BIGINT),
        -1 AS row_delta
    FROM {{ ref('mart_weekly_coverage') }}

)

SELECT
    week_start,
    sum(expected_hours) AS expected_delta,
    sum(ingested_hours) AS ingested_delta,
    sum(transformed_hours) AS transformed_delta,
    sum(candidate_hours) AS candidate_delta,
    sum(verified_hours) AS verified_delta,
    sum(row_delta) AS record_delta
FROM combined
GROUP BY week_start
HAVING sum(expected_hours) != 0
    OR sum(ingested_hours) != 0
    OR sum(transformed_hours) != 0
    OR sum(candidate_hours) != 0
    OR sum(verified_hours) != 0
    OR sum(row_delta) != 0

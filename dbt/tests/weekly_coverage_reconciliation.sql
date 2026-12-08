WITH combined AS (

    SELECT
        week_start,
        toInt64(expected_hours) AS expected_hours,
        toInt64(ingested_hours) AS ingested_hours,
        toInt64(transformed_hours) AS transformed_hours,
        toInt64(loaded_candidate_hours) AS candidate_hours,
        toInt64(verified_loaded_hours) AS verified_hours,
        1 AS row_delta

    FROM {{ source('silver', 'archive_coverage') }}

    UNION ALL

    SELECT
        week_start,
        -toInt64(expected_hours),
        -toInt64(ingested_hours),
        -toInt64(transformed_hours),
        -toInt64(loaded_candidate_hours),
        -toInt64(verified_loaded_hours),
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

HAVING expected_delta != 0
    OR ingested_delta != 0
    OR transformed_delta != 0
    OR candidate_delta != 0
    OR verified_delta != 0
    OR record_delta != 0
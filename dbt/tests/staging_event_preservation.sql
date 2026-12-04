
WITH combined AS (

    SELECT
        event_id,
        toInt64(1) AS row_difference

    FROM {{ source('silver', 'github_events') }}

    UNION ALL

    SELECT
        event_id,
        toInt64(-1) AS row_difference

    FROM {{ ref('stg_github_events') }}

)

SELECT
    event_id,
    sum(row_difference) AS unmatched_rows

FROM combined

GROUP BY event_id

HAVING unmatched_rows != 0

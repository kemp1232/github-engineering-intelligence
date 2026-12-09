WITH combined AS (

    SELECT
        event_id,
        CAST(1 AS BIGINT) AS row_difference
    FROM {{ source('inputs', 'silver_events') }}

    UNION ALL

    SELECT
        event_id,
        CAST(-1 AS BIGINT) AS row_difference
    FROM {{ ref('stg_github_events') }}

)

SELECT
    event_id,
    sum(row_difference) AS unmatched_rows
FROM combined
GROUP BY event_id
HAVING sum(row_difference) != 0

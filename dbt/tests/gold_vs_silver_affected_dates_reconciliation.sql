-- Every Silver row of an affected date is counted exactly once in repository_daily, and
-- every affected date with Silver rows exists in the mart (and vice versa).
WITH silver AS (

    SELECT event_date, CAST(count(*) AS BIGINT) AS events
    FROM {{ source('inputs', 'silver_events') }}
    GROUP BY event_date

),

gold AS (

    SELECT event_date, CAST(sum(total_events) AS BIGINT) AS events
    FROM {{ ref('mart_repository_daily') }}
    WHERE {{ is_affected() }}
    GROUP BY event_date

)

SELECT
    coalesce(s.event_date, g.event_date) AS event_date,
    s.events AS silver_events,
    g.events AS gold_events
FROM silver AS s
FULL OUTER JOIN gold AS g
    ON s.event_date = g.event_date
WHERE s.events IS DISTINCT FROM g.events


SELECT
    'mart_repository_daily' AS model,

    event_date,

    count() AS row_count,

    sum(total_events) AS event_count,

    sumWithOverflow(
        cityHash64(toJSONString(tuple(*)))
    ) AS content_checksum

FROM github_analytics_gold.mart_repository_daily

GROUP BY event_date

UNION ALL

SELECT
    'mart_contributor_daily' AS model,

    event_date,

    count() AS row_count,

    sum(total_events) AS event_count,

    sumWithOverflow(
        cityHash64(toJSONString(tuple(*)))
    ) AS content_checksum

FROM github_analytics_gold.mart_contributor_daily

GROUP BY event_date

ORDER BY
    model,
    event_date;

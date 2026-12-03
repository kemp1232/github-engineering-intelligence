
-- 1. Verify materialized metrics

SELECT
    count() AS total_rows,

    uniqExact(
        tuple(event_date, repo_id)
    ) AS unique_grain,

    sum(total_events) AS summed_events,
    sum(bot_events) AS summed_bot_events,
    sum(other_events) AS summed_other_events,
    sum(star_events) AS summed_star_events,
    sum(prs_opened) AS summed_prs_opened,
    sum(prs_merged) AS summed_prs_merged,
    sum(issues_opened) AS summed_issues_opened,

    sum(issue_closure_events)
        AS summed_issue_closure_events

FROM github_analytics.benchmark_repository_daily;


-- 2. Compare physical storage consumption

SELECT
    table,

    sum(rows) AS stored_rows,

    formatReadableSize(
        sum(bytes_on_disk)
    ) AS disk_size,

    formatReadableSize(
        sum(data_compressed_bytes)
    ) AS compressed_size,

    formatReadableSize(
        sum(data_uncompressed_bytes)
    ) AS uncompressed_size,

    round(
        sum(data_uncompressed_bytes)
        / nullIf(sum(data_compressed_bytes), 0),
        2
    ) AS compression_ratio

FROM system.parts

WHERE database = 'github_analytics'
    AND active
    AND table IN (
        'github_events',
        'benchmark_repository_daily'
    )

GROUP BY table

ORDER BY stored_rows DESC;


-- 3. Compare daily event totals

SELECT
    event_date,

    sum(silver_events) AS silver_total,

    sum(gold_events) AS gold_total,

    silver_total = gold_total AS counts_match

FROM (
    SELECT
        event_date,
        count() AS silver_events,
        toUInt64(0) AS gold_events

    FROM github_analytics.github_events

    GROUP BY event_date

    UNION ALL

    SELECT
        event_date,
        toUInt64(0) AS silver_events,
        sum(total_events) AS gold_events

    FROM github_analytics.benchmark_repository_daily

    GROUP BY event_date
)

GROUP BY event_date

ORDER BY event_date;

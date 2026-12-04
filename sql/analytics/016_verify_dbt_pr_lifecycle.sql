
-- 1. Verify grain and event totals

SELECT
    count() AS gold_rows,

    uniqExact(
        tuple(repo_id, pr_id)
    ) AS unique_grain,

    sum(total_events)
        AS summed_events,

    sum(opened_events)
        AS summed_opened_events,

    sum(merged_events)
        AS summed_merged_events,

    sum(closed_events)
        AS summed_closed_events,

    sum(reopened_events)
        AS summed_reopened_events,

    countIf(merged_at IS NOT NULL)
        AS observed_merged_prs,

    countIf(duration_status = 'measurable')
        AS measurable_durations,

    countIf(duration_status = 'missing_opened_event')
        AS missing_opened_events,

    countIf(duration_status = 'invalid_duration')
        AS invalid_durations,

    round(
        measurable_durations * 100.0
        / nullIf(observed_merged_prs, 0),
        2
    ) AS duration_coverage_pct

FROM github_analytics_gold.mart_pr_lifecycle;


-- 2. Observed lifecycle status

SELECT
    observed_status,
    count() AS pull_requests

FROM github_analytics_gold.mart_pr_lifecycle

GROUP BY observed_status

ORDER BY pull_requests DESC;


-- 3. Duration distribution

SELECT
    count() AS sample_size,

    round(
        avg(merge_duration_seconds) / 3600,
        2
    ) AS avg_merge_hours,

    round(
        quantileExact(0.5)(
            merge_duration_seconds
        ) / 3600,
        2
    ) AS median_merge_hours,

    round(
        quantileExact(0.9)(
            merge_duration_seconds
        ) / 3600,
        2
    ) AS p90_merge_hours

FROM github_analytics_gold.mart_pr_lifecycle

WHERE duration_status = 'measurable';


-- 4. Physical storage

SELECT
    name,
    engine,
    sorting_key,
    total_rows,

    formatReadableSize(total_bytes)
        AS storage_size

FROM system.tables

WHERE database = 'github_analytics_gold'
    AND name = 'mart_pr_lifecycle';

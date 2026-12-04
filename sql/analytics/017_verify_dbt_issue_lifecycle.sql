
-- 1. Verify grain and event counts

SELECT
    count() AS gold_rows,

    uniqExact(
        tuple(repo_id, issue_id)
    ) AS unique_grain,

    sum(total_events)
        AS summed_events,

    sum(opened_events)
        AS summed_opened_events,

    sum(closed_events)
        AS summed_closed_events,

    sum(reopened_events)
        AS summed_reopened_events,

    countIf(closed_events > 0)
        AS observed_closed_issues,

    countIf(duration_status = 'missing_timestamps')
        AS missing_timestamps,

    countIf(duration_status = 'invalid_duration')
        AS invalid_durations,

    countIf(duration_status = 'measurable')
        AS measurable_durations,

    round(
        measurable_durations * 100.0
        / nullIf(observed_closed_issues, 0),
        2
    ) AS duration_coverage_pct,

    countIf(
        observed_status = 'open_observed'
        AND closed_events > 0
    ) AS open_after_observed_closure

FROM github_analytics_gold.mart_issue_lifecycle;


-- 2. Observed lifecycle status

SELECT
    observed_status,
    count() AS issues

FROM github_analytics_gold.mart_issue_lifecycle

GROUP BY observed_status

ORDER BY issues DESC;


-- 3. Duration statistics

SELECT
    count() AS sample_size,

    round(
        avg(resolution_duration_seconds) / 3600,
        2
    ) AS avg_closure_hours,

    round(
        quantileExact(0.5)(
            resolution_duration_seconds
        ) / 3600,
        2
    ) AS median_closure_hours,

    round(
        quantileExact(0.9)(
            resolution_duration_seconds
        ) / 3600,
        2
    ) AS p90_closure_hours,

    round(
        max(resolution_duration_seconds) / 3600,
        2
    ) AS max_closure_hours

FROM github_analytics_gold.mart_issue_lifecycle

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
    AND name = 'mart_issue_lifecycle';

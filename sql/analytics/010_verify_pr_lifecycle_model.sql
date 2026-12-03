
WITH pr_lifecycle AS (
    SELECT
        repo_id,
        pr_id,

        minOrNullIf(
            event_at,
            action = 'opened'
        ) AS opened_at,

        minOrNullIf(
            event_at,
            action = 'merged'
        ) AS merged_at,

        countIf(
            action = 'opened'
        ) AS opened_events,

        countIf(
            action = 'merged'
        ) AS merged_events,

        countIf(
            action = 'closed'
        ) AS closed_events,

        countIf(
            action = 'reopened'
        ) AS reopened_events,

        count() AS total_events

    FROM github_analytics.github_events

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id
),

pr_metrics AS (
    SELECT
        *,

        if(
            opened_at IS NOT NULL
            AND merged_at IS NOT NULL
            AND merged_at >= opened_at,

            dateDiff(
                'second',
                opened_at,
                merged_at
            ),

            NULL
        ) AS merge_duration_seconds

    FROM pr_lifecycle
)

SELECT
    count() AS gold_rows,

    uniqExact(
        tuple(p.repo_id, p.pr_id)
    ) AS unique_grain,

    gold_rows - unique_grain AS duplicate_grain,

    sum(p.total_events) AS summed_total_events,

    sum(p.opened_events) AS summed_opened_events,

    sum(p.merged_events) AS summed_merged_events,

    sum(p.closed_events) AS summed_closed_events,

    sum(p.reopened_events) AS summed_reopened_events,

    countIf(
        p.merged_events > 0
    ) AS observed_merged_prs,

    count(p.merge_duration_seconds)
        AS measurable_durations,

    countIf(
        p.merged_events > 0
        AND p.merge_duration_seconds IS NULL
    ) AS unknown_durations,

    countIf(
        p.merged_at < p.opened_at
    ) AS invalid_durations,

    round(
        measurable_durations * 100.0
        / nullIf(observed_merged_prs, 0),
        2
    ) AS duration_coverage_pct

FROM pr_metrics AS p;


-- Observed lifecycle status distribution

WITH pr_lifecycle AS (
    SELECT
        repo_id,
        pr_id,

        countIf(
            action = 'merged'
        ) AS merged_events,

        argMaxIf(
            action,
            tuple(event_at, event_id),
            action IN (
                'opened',
                'reopened',
                'merged',
                'closed'
            )
        ) AS latest_lifecycle_action

    FROM github_analytics.github_events

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id
),

classified AS (
    SELECT
        multiIf(
            merged_events > 0,
                'merged',

            latest_lifecycle_action = 'closed',
                'closed',

            latest_lifecycle_action IN (
                'opened',
                'reopened'
            ),
                'open_observed',

            'unknown'
        ) AS observed_status

    FROM pr_lifecycle
)

SELECT
    observed_status,
    count() AS pull_requests

FROM classified

GROUP BY observed_status

ORDER BY pull_requests DESC;


WITH issue_lifecycle AS (
    SELECT
        repo_id,
        issue_id,

        argMaxIf(
            tuple(
                issue_created_at,
                issue_closed_at
            ),
            tuple(event_at, event_id),
            action = 'closed'
        ) AS latest_closure,

        argMaxIf(
            action,
            tuple(event_at, event_id),
            action IN (
                'opened',
                'reopened',
                'closed'
            )
        ) AS latest_lifecycle_action,

        countIf(
            action = 'opened'
        ) AS opened_events,

        countIf(
            action = 'closed'
        ) AS closed_events,

        countIf(
            action = 'reopened'
        ) AS reopened_events,

        count() AS total_events

    FROM github_analytics.github_events

    WHERE event_type = 'IssuesEvent'
        AND issue_id IS NOT NULL

    GROUP BY
        repo_id,
        issue_id
),

issue_metrics AS (
    SELECT
        *,

        if(
            closed_events > 0,
            latest_closure.1,
            NULL
        ) AS closure_created_at,

        if(
            closed_events > 0,
            latest_closure.2,
            NULL
        ) AS closed_at,

        multiIf(
            latest_lifecycle_action = 'closed',
                'closed',

            latest_lifecycle_action IN (
                'opened',
                'reopened'
            ),
                'open_observed',

            'unknown'
        ) AS observed_status

    FROM issue_lifecycle
)

SELECT
    count() AS gold_rows,

    uniqExact(
        tuple(i.repo_id, i.issue_id)
    ) AS unique_grain,

    gold_rows - unique_grain AS duplicate_grain,

    sum(i.total_events) AS summed_total_events,

    sum(i.opened_events) AS summed_opened_events,

    sum(i.closed_events) AS summed_closed_events,

    sum(i.reopened_events) AS summed_reopened_events,

    countIf(
        i.closed_events > 0
    ) AS observed_closed_issues,

    countIf(
        i.closed_events > 0
        AND (
            i.closure_created_at IS NULL
            OR i.closed_at IS NULL
        )
    ) AS missing_timestamps,

    countIf(
        i.closed_at < i.closure_created_at
    ) AS invalid_durations,

    countIf(
        i.closed_at >= i.closure_created_at
    ) AS measurable_durations,

    round(
        measurable_durations * 100.0
        / nullIf(observed_closed_issues, 0),
        2
    ) AS duration_coverage_pct,

    countIf(
        i.observed_status = 'open_observed'
        AND i.closed_events > 0
    ) AS open_after_observed_closure

FROM issue_metrics AS i;


-- Observed lifecycle status distribution

WITH issue_lifecycle AS (
    SELECT
        repo_id,
        issue_id,

        argMaxIf(
            action,
            tuple(event_at, event_id),
            action IN (
                'opened',
                'reopened',
                'closed'
            )
        ) AS latest_lifecycle_action

    FROM github_analytics.github_events

    WHERE event_type = 'IssuesEvent'
        AND issue_id IS NOT NULL

    GROUP BY
        repo_id,
        issue_id
),

classified AS (
    SELECT
        multiIf(
            latest_lifecycle_action = 'closed',
                'closed',

            latest_lifecycle_action IN (
                'opened',
                'reopened'
            ),
                'open_observed',

            'unknown'
        ) AS observed_status

    FROM issue_lifecycle
)

SELECT
    observed_status,
    count() AS issues

FROM classified

GROUP BY observed_status

ORDER BY issues DESC;

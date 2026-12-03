
-- 1. Inspect issue actions and timestamp completeness

SELECT
    action,
    count() AS total_events,
    uniqExact(issue_id) AS unique_issues,
    count(issue_created_at) AS has_created_at,
    count(issue_closed_at) AS has_closed_at,

    countIf(
        issue_closed_at >= issue_created_at
    ) AS valid_durations,

    countIf(
        issue_closed_at < issue_created_at
    ) AS invalid_durations

FROM github_analytics.github_events

WHERE event_type = 'IssuesEvent'

GROUP BY action

ORDER BY total_events DESC;


-- 2. Sample issue resolution durations
-- Select the most recent observed closure per issue.

WITH issue_closures AS (
    SELECT
        repo_id,
        issue_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        argMax(
            tuple(
                issue_number,
                issue_created_at,
                issue_closed_at
            ),
            tuple(event_at, event_id)
        ) AS closure

    FROM github_analytics.github_events

    WHERE event_type = 'IssuesEvent'
        AND action = 'closed'
        AND issue_id IS NOT NULL

    GROUP BY
        repo_id,
        issue_id
)

SELECT
    repository,
    issue_id,
    closure.1 AS issue_number,
    closure.2 AS created_at,
    closure.3 AS closed_at,

    round(
        dateDiff(
            'second',
            created_at,
            closed_at
        ) / 3600.0,
        2
    ) AS resolution_hours

FROM issue_closures

WHERE created_at IS NOT NULL
    AND closed_at IS NOT NULL
    AND closed_at >= created_at

ORDER BY closed_at DESC

LIMIT 20;


-- 3. Measure issue resolution coverage

WITH issue_closures AS (
    SELECT
        repo_id,
        issue_id,

        argMax(
            tuple(
                issue_created_at,
                issue_closed_at
            ),
            tuple(event_at, event_id)
        ) AS closure

    FROM github_analytics.github_events

    WHERE event_type = 'IssuesEvent'
        AND action = 'closed'
        AND issue_id IS NOT NULL

    GROUP BY
        repo_id,
        issue_id
)

SELECT
    count() AS observed_closed_issues,

    countIf(
        closure.1 IS NOT NULL
        AND closure.2 IS NOT NULL
    ) AS complete_timestamps,

    countIf(
        closure.1 IS NULL
        OR closure.2 IS NULL
    ) AS missing_timestamps,

    countIf(
        closure.2 < closure.1
    ) AS invalid_durations,

    countIf(
        closure.2 >= closure.1
    ) AS measurable_durations,

    round(
        measurable_durations * 100.0
        / nullIf(observed_closed_issues, 0),
        2
    ) AS resolution_coverage_pct

FROM issue_closures;


-- 4. Issue resolution duration statistics

WITH issue_closures AS (
    SELECT
        repo_id,
        issue_id,

        argMax(
            tuple(
                issue_created_at,
                issue_closed_at
            ),
            tuple(event_at, event_id)
        ) AS closure

    FROM github_analytics.github_events

    WHERE event_type = 'IssuesEvent'
        AND action = 'closed'
        AND issue_id IS NOT NULL

    GROUP BY
        repo_id,
        issue_id
),

resolution_durations AS (
    SELECT
        dateDiff(
            'second',
            closure.1,
            closure.2
        ) / 3600.0 AS duration_hours

    FROM issue_closures

    WHERE closure.1 IS NOT NULL
        AND closure.2 IS NOT NULL
        AND closure.2 >= closure.1
)

SELECT
    count() AS sample_size,

    round(minOrNull(duration_hours), 2)
        AS min_hours,

    round(avgOrNull(duration_hours), 2)
        AS average_hours,

    round(medianOrNull(duration_hours), 2)
        AS median_hours,

    round(quantileOrNull(0.90)(duration_hours), 2)
        AS p90_hours,

    round(maxOrNull(duration_hours), 2)
        AS max_hours

FROM resolution_durations;


-- 5. Issue closure timestamps that predate
-- our available ingestion window

SELECT
    count() AS closure_events,

    countIf(
        issue_created_at < toDateTime(
            '2026-11-01 00:00:00',
            'UTC'
        )
    ) AS created_before_ingestion_window,

    countIf(
        issue_closed_at IS NULL
    ) AS missing_closed_at

FROM github_analytics.github_events

WHERE event_type = 'IssuesEvent'
    AND action = 'closed';

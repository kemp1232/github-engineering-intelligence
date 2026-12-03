
-- 1. Reconstruct sample pull request lifecycles

WITH pr_lifecycle AS (
    SELECT
        repo_id,
        pr_id,
        argMax(repo_name, event_at) AS repository,
        any(pr_number) AS pull_request_number,

        minOrNullIf(
            event_at,
            action = 'opened'
        ) AS opened_at,

        minOrNullIf(
            event_at,
            action = 'merged'
        ) AS merged_at,

        maxOrNullIf(
            event_at,
            action = 'closed'
        ) AS closed_at,

        countIf(action = 'opened') AS opened_events,
        countIf(action = 'merged') AS merged_events,
        countIf(action = 'closed') AS closed_events,

        count() AS total_events

    FROM github_analytics.github_events

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id
)

SELECT
    repository,
    pull_request_number,
    opened_at,
    merged_at,
    closed_at,

    round(
        dateDiff(
            'second',
            opened_at,
            merged_at
        ) / 3600.0,
        2
    ) AS merge_duration_hours,

    total_events

FROM pr_lifecycle

WHERE opened_at IS NOT NULL
    AND merged_at IS NOT NULL
    AND merged_at >= opened_at

ORDER BY merged_at DESC
LIMIT 20;


-- 2. Measure lifecycle reconstruction coverage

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
        ) AS merged_at

    FROM github_analytics.github_events

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id
)

SELECT
    count() AS observed_pull_requests,

    countIf(
        opened_at IS NOT NULL
    ) AS observed_opened,

    countIf(
        merged_at IS NOT NULL
    ) AS observed_merged,

    countIf(
        opened_at IS NOT NULL
        AND merged_at IS NOT NULL
    ) AS matched_lifecycles,

    countIf(
        opened_at IS NULL
        AND merged_at IS NOT NULL
    ) AS merged_without_opened,

    countIf(
        opened_at IS NOT NULL
        AND merged_at IS NULL
    ) AS opened_without_merged,

    countIf(
        merged_at < opened_at
    ) AS invalid_duration,

    countIf(
        merged_at >= opened_at
    ) AS measurable_merge_durations,

    round(
        measurable_merge_durations * 100.0
        / nullIf(observed_merged, 0),
        2
    ) AS merge_duration_coverage_pct

FROM pr_lifecycle;


-- 3. Calculate merge duration statistics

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
        ) AS merged_at

    FROM github_analytics.github_events

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id
),

merge_durations AS (
    SELECT
        dateDiff(
            'second',
            opened_at,
            merged_at
        ) / 3600.0 AS duration_hours

    FROM pr_lifecycle

    WHERE opened_at IS NOT NULL
        AND merged_at IS NOT NULL
        AND merged_at >= opened_at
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

FROM merge_durations;

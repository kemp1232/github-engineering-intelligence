
-- Pull request lifecycle model
-- Grain: repository + pull request ID

WITH pr_lifecycle AS (
    SELECT
        repo_id,
        pr_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        argMax(
            pr_number,
            tuple(event_at, event_id)
        ) AS pull_request_number,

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

        argMaxIf(
            action,
            tuple(event_at, event_id),
            action IN (
                'opened',
                'reopened',
                'merged',
                'closed'
            )
        ) AS latest_lifecycle_action,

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

        count() AS total_events,

        uniqExact(actor_id) AS participating_actors,

        countIf(
            endsWith(
                lower(ifNull(actor_login, '')),
                '[bot]'
            )
        ) AS bot_events,

        min(event_at) AS first_observed_event,

        max(event_at) AS last_observed_event

    FROM github_analytics.github_events

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id
)

SELECT
    *,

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
    ) AS observed_status,

    multiIf(
        merged_at IS NULL,
            'merge_not_observed',

        opened_at IS NULL,
            'missing_opened_event',

        merged_at < opened_at,
            'invalid_duration',

        'measurable'
    ) AS duration_status,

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

ORDER BY last_observed_event DESC

LIMIT 20;

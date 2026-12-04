
{{
    config(
        materialized='table',
        engine='MergeTree()',
        order_by=['repo_id', 'pr_id']
    )
}}

WITH pr_lifecycle AS (

    SELECT
        repo_id,

        assumeNotNull(pr_id) AS pr_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        argMax(
            tuple(pr_number),
            tuple(event_at, event_id)
        ).1 AS pr_number,

        minOrNullIf(
            event_at,
            is_pr_opened
        ) AS opened_at,

        minOrNullIf(
            event_at,
            is_pr_merged
        ) AS merged_at,

        maxOrNullIf(
            event_at,
            is_pr_closed
        ) AS closed_at,

        argMaxIf(
            action,
            tuple(event_at, event_id),
            ifNull(action, '') IN (
                'opened',
                'reopened',
                'merged',
                'closed'
            )
        ) AS latest_lifecycle_action,

        countIf(is_pr_opened)
            AS opened_events,

        countIf(is_pr_merged)
            AS merged_events,

        countIf(is_pr_closed)
            AS closed_events,

        countIf(is_pr_reopened)
            AS reopened_events,

        count() AS total_events,

        uniqExact(actor_id)
            AS participating_actors,

        countIf(is_detected_bot)
            AS bot_events,

        countIf(NOT is_detected_bot)
            AS other_events,

        min(event_at)
            AS first_observed_event,

        max(event_at)
            AS last_observed_event

    FROM {{ ref('stg_github_events') }}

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

        ifNull(latest_lifecycle_action, '') = 'closed',
            'closed',

        ifNull(latest_lifecycle_action, '') IN (
            'opened', 'reopened'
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

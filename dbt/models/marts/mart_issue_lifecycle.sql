
{{
    config(
        materialized='table',
        engine='MergeTree()',
        order_by=['repo_id', 'issue_id']
    )
}}

WITH issue_lifecycle AS (

    SELECT
        repo_id,

        assumeNotNull(issue_id) AS issue_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        argMax(
            tuple(issue_number),
            tuple(event_at, event_id)
        ).1 AS issue_number,

        minOrNull(
            issue_created_at
        ) AS created_at,

        minOrNullIf(
            event_at,
            is_issue_opened
        ) AS opened_event_at,

        argMaxIf(
            tuple(
                issue_created_at,
                issue_closed_at
            ),
            tuple(event_at, event_id),
            is_issue_closed
        ) AS latest_closure,

        argMax(
            tuple(issue_state),
            tuple(event_at, event_id)
        ).1 AS latest_reported_state,

        argMaxIf(
            action,
            tuple(event_at, event_id),
            ifNull(action, '') IN (
                'opened',
                'reopened',
                'closed'
            )
        ) AS latest_lifecycle_action,

        countIf(is_issue_opened)
            AS opened_events,

        countIf(is_issue_closed)
            AS closed_events,

        countIf(is_issue_reopened)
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
        ) AS closed_at

    FROM issue_lifecycle

)

SELECT
    *,

    multiIf(
        ifNull(latest_lifecycle_action, '') = 'closed',
            'closed',

        ifNull(latest_lifecycle_action, '') IN (
            'opened', 'reopened'
        ),
            'open_observed',

        'unknown'
    ) AS observed_status,

    multiIf(
        closed_events = 0,
            'closure_not_observed',

        closure_created_at IS NULL
            OR closed_at IS NULL,
            'missing_timestamps',

        closed_at < closure_created_at,
            'invalid_duration',

        'measurable'
    ) AS duration_status,

    if(
        closure_created_at IS NOT NULL
        AND closed_at IS NOT NULL
        AND closed_at >= closure_created_at,

        dateDiff(
            'second',
            closure_created_at,
            closed_at
        ),

        NULL
    ) AS resolution_duration_seconds

FROM issue_metrics


SELECT *

FROM {{ ref('mart_issue_lifecycle') }}

WHERE
    total_events = 0

    OR total_events != bot_events + other_events

    OR participating_actors > total_events

    OR opened_events
        + closed_events
        + reopened_events > total_events

    OR first_observed_event > last_observed_event

    OR (
        opened_events = 0
        AND opened_event_at IS NOT NULL
    )

    OR (
        opened_events > 0
        AND opened_event_at IS NULL
    )

    OR (
        closed_events = 0
        AND (
            closed_at IS NOT NULL
            OR closure_created_at IS NOT NULL
        )
    )

    OR observed_status != multiIf(
        ifNull(latest_lifecycle_action, '') = 'closed',
            'closed',

        ifNull(latest_lifecycle_action, '') IN (
            'opened', 'reopened'
        ),
            'open_observed',

        'unknown'
    )

    OR duration_status != multiIf(
        closed_events = 0,
            'closure_not_observed',

        closure_created_at IS NULL
            OR closed_at IS NULL,
            'missing_timestamps',

        closed_at < closure_created_at,
            'invalid_duration',

        'measurable'
    )

    OR (
        duration_status = 'measurable'
        AND (
            resolution_duration_seconds IS NULL

            OR resolution_duration_seconds < 0

            OR resolution_duration_seconds != dateDiff(
                'second',
                closure_created_at,
                closed_at
            )
        )
    )

    OR (
        duration_status != 'measurable'
        AND resolution_duration_seconds IS NOT NULL
    )

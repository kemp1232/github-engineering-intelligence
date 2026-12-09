SELECT *
FROM {{ ref('mart_issue_lifecycle') }}
WHERE
    total_events = 0
    OR total_events != bot_events + other_events
    OR participating_actors > total_events
    OR opened_events + closed_events + reopened_events > total_events
    OR first_observed_event > last_observed_event
    OR (opened_events = 0 AND opened_event_at IS NOT NULL)
    OR (opened_events > 0 AND opened_event_at IS NULL)
    OR (closed_events = 0 AND (closed_at IS NOT NULL OR closure_created_at IS NOT NULL))
    OR observed_status != CASE
        WHEN coalesce(latest_lifecycle_action, '') = 'closed' THEN 'closed'
        WHEN coalesce(latest_lifecycle_action, '') IN ('opened', 'reopened') THEN 'open_observed'
        ELSE 'unknown'
    END
    OR duration_status != CASE
        WHEN closed_events = 0 THEN 'closure_not_observed'
        WHEN closure_created_at IS NULL OR closed_at IS NULL THEN 'missing_timestamps'
        WHEN closed_at < closure_created_at THEN 'invalid_duration'
        ELSE 'measurable'
    END
    OR (
        duration_status = 'measurable'
        AND (
            resolution_duration_seconds IS NULL
            OR resolution_duration_seconds < 0
            OR resolution_duration_seconds != date_diff('second', closure_created_at, closed_at)
        )
    )
    OR (duration_status != 'measurable' AND resolution_duration_seconds IS NOT NULL)

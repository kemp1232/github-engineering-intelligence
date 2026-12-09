SELECT *
FROM {{ ref('mart_pr_lifecycle') }}
WHERE
    total_events = 0
    OR total_events != bot_events + other_events
    OR participating_actors > total_events
    OR opened_events + merged_events + closed_events + reopened_events > total_events
    OR first_observed_event > last_observed_event
    OR (opened_events = 0 AND opened_at IS NOT NULL)
    OR (opened_events > 0 AND opened_at IS NULL)
    OR (merged_events = 0 AND merged_at IS NOT NULL)
    OR (merged_events > 0 AND merged_at IS NULL)
    OR (merged_events > 0 AND observed_status != 'merged')
    OR (observed_status = 'merged' AND merged_events = 0)
    OR duration_status != CASE
        WHEN merged_at IS NULL THEN 'merge_not_observed'
        WHEN opened_at IS NULL THEN 'missing_opened_event'
        WHEN merged_at < opened_at THEN 'invalid_duration'
        ELSE 'measurable'
    END
    OR (
        duration_status = 'measurable'
        AND (
            merge_duration_seconds IS NULL
            OR merge_duration_seconds < 0
            OR merge_duration_seconds != date_diff('second', opened_at, merged_at)
        )
    )
    OR (duration_status != 'measurable' AND merge_duration_seconds IS NOT NULL)

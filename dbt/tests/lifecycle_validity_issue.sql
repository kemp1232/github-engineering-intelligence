SELECT *
FROM {{ ref('mart_issue_lifecycle') }}
WHERE opened_event_at < first_observed_event
    OR opened_event_at > last_observed_event
    OR resolution_duration_seconds < 0
    OR (observed_status = 'closed' AND closed_events = 0)
    OR (duration_status = 'measurable' AND closed_events = 0)

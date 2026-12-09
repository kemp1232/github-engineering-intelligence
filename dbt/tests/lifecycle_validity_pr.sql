SELECT *
FROM {{ ref('mart_pr_lifecycle') }}
WHERE opened_at < first_observed_event
    OR opened_at > last_observed_event
    OR merged_at < first_observed_event
    OR merged_at > last_observed_event
    OR closed_at > last_observed_event
    OR merge_duration_seconds < 0
    OR (observed_status = 'closed' AND merged_events > 0)
    OR observed_status NOT IN ('merged', 'closed', 'open_observed', 'unknown')

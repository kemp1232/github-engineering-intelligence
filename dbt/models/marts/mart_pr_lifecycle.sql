-- Grain: repository and pull request. Ported from 70c251c; source is the full-history
-- lifecycle extract (persisted state + affected dates) instead of all Silver events.

WITH pr_lifecycle AS (

    SELECT
        repo_id,
        pr_id,
        first(repo_name ORDER BY event_at DESC, event_id DESC) AS repository,
        first(pr_number ORDER BY event_at DESC, event_id DESC) AS pr_number,
        min(event_at) FILTER (WHERE is_pr_opened) AS opened_at,
        min(event_at) FILTER (WHERE is_pr_merged) AS merged_at,
        max(event_at) FILTER (WHERE is_pr_closed) AS closed_at,
        first(action ORDER BY event_at DESC, event_id DESC)
            FILTER (WHERE coalesce(action, '') IN ('opened', 'reopened', 'merged', 'closed'))
            AS latest_lifecycle_action,
        count(*) FILTER (WHERE is_pr_opened) AS opened_events,
        count(*) FILTER (WHERE is_pr_merged) AS merged_events,
        count(*) FILTER (WHERE is_pr_closed) AS closed_events,
        count(*) FILTER (WHERE is_pr_reopened) AS reopened_events,
        count(*) AS total_events,
        count(DISTINCT actor_id) AS participating_actors,
        count(*) FILTER (WHERE is_detected_bot) AS bot_events,
        count(*) FILTER (WHERE NOT is_detected_bot) AS other_events,
        min(event_at) AS first_observed_event,
        max(event_at) AS last_observed_event

    FROM {{ ref('int_lifecycle_events') }}

    WHERE event_type = 'PullRequestEvent'
        AND pr_id IS NOT NULL

    GROUP BY
        repo_id,
        pr_id

)

SELECT
    *,

    CASE
        WHEN merged_events > 0 THEN 'merged'
        WHEN coalesce(latest_lifecycle_action, '') = 'closed' THEN 'closed'
        WHEN coalesce(latest_lifecycle_action, '') IN ('opened', 'reopened') THEN 'open_observed'
        ELSE 'unknown'
    END AS observed_status,

    CASE
        WHEN merged_at IS NULL THEN 'merge_not_observed'
        WHEN opened_at IS NULL THEN 'missing_opened_event'
        WHEN merged_at < opened_at THEN 'invalid_duration'
        ELSE 'measurable'
    END AS duration_status,

    CASE
        WHEN opened_at IS NOT NULL AND merged_at IS NOT NULL AND merged_at >= opened_at
            THEN date_diff('second', opened_at, merged_at)
    END AS merge_duration_seconds

FROM pr_lifecycle

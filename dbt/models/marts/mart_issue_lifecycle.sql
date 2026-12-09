-- Grain: repository and issue. Ported from 70c251c; source is the full-history lifecycle
-- extract. The legacy internal tuple column latest_closure is expanded into
-- closure_created_at / closed_at only.

WITH issue_lifecycle AS (

    SELECT
        repo_id,
        issue_id,
        first(repo_name ORDER BY event_at DESC, event_id DESC) AS repository,
        first(issue_number ORDER BY event_at DESC, event_id DESC) AS issue_number,
        min(issue_created_at) AS created_at,
        min(event_at) FILTER (WHERE is_issue_opened) AS opened_event_at,
        first(issue_created_at ORDER BY event_at DESC, event_id DESC)
            FILTER (WHERE is_issue_closed) AS latest_closure_created_at,
        first(issue_closed_at ORDER BY event_at DESC, event_id DESC)
            FILTER (WHERE is_issue_closed) AS latest_closure_closed_at,
        first(issue_state ORDER BY event_at DESC, event_id DESC) AS latest_reported_state,
        first(action ORDER BY event_at DESC, event_id DESC)
            FILTER (WHERE coalesce(action, '') IN ('opened', 'reopened', 'closed'))
            AS latest_lifecycle_action,
        count(*) FILTER (WHERE is_issue_opened) AS opened_events,
        count(*) FILTER (WHERE is_issue_closed) AS closed_events,
        count(*) FILTER (WHERE is_issue_reopened) AS reopened_events,
        count(*) AS total_events,
        count(DISTINCT actor_id) AS participating_actors,
        count(*) FILTER (WHERE is_detected_bot) AS bot_events,
        count(*) FILTER (WHERE NOT is_detected_bot) AS other_events,
        min(event_at) AS first_observed_event,
        max(event_at) AS last_observed_event

    FROM {{ ref('int_lifecycle_events') }}

    WHERE event_type = 'IssuesEvent'
        AND issue_id IS NOT NULL

    GROUP BY
        repo_id,
        issue_id

),

issue_metrics AS (

    SELECT
        * EXCLUDE (latest_closure_created_at, latest_closure_closed_at),
        CASE WHEN closed_events > 0 THEN latest_closure_created_at END AS closure_created_at,
        CASE WHEN closed_events > 0 THEN latest_closure_closed_at END AS closed_at
    FROM issue_lifecycle

)

SELECT
    *,

    CASE
        WHEN coalesce(latest_lifecycle_action, '') = 'closed' THEN 'closed'
        WHEN coalesce(latest_lifecycle_action, '') IN ('opened', 'reopened') THEN 'open_observed'
        ELSE 'unknown'
    END AS observed_status,

    CASE
        WHEN closed_events = 0 THEN 'closure_not_observed'
        WHEN closure_created_at IS NULL OR closed_at IS NULL THEN 'missing_timestamps'
        WHEN closed_at < closure_created_at THEN 'invalid_duration'
        ELSE 'measurable'
    END AS duration_status,

    CASE
        WHEN closure_created_at IS NOT NULL
            AND closed_at IS NOT NULL
            AND closed_at >= closure_created_at
            THEN date_diff('second', closure_created_at, closed_at)
    END AS resolution_duration_seconds

FROM issue_metrics

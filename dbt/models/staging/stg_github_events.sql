SELECT
    event_id,
    event_type,
    event_at,
    event_date,
    event_hour,
    is_public,

    actor_id,
    actor_login,

    repo_id,
    repo_name,

    org_id,
    org_login,

    action,

    issue_id,
    issue_number,
    issue_state,
    issue_created_at,
    issue_closed_at,

    pr_id,
    pr_number,
    pr_state,
    pr_merged,
    pr_created_at,
    pr_closed_at,
    pr_merged_at,

    source_file,

    {{ event_flags() }}

FROM {{ source('inputs', 'silver_events') }}

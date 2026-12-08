SELECT
    event_date,
    repo_id,
    actor_id,
    total_events,
    bot_events,
    other_events,
    contribution_events,
    bot_contribution_events,
    qualifying_contribution_events
FROM {{ ref('mart_contributor_daily') }}
WHERE contribution_events > total_events

    OR bot_contribution_events > bot_events

    OR qualifying_contribution_events > other_events

    OR contribution_events != (
        bot_contribution_events
        + qualifying_contribution_events
    )
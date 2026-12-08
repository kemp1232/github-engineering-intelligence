SELECT *
FROM {{ ref('mart_contributor_weekly') }}
WHERE qualifying_contribution_events = 0

    OR active_contribution_days = 0

    OR active_contribution_days > 7

    OR active_contribution_days > qualifying_contribution_events

    OR contribution_events > total_events

    OR contribution_events != (
        bot_contribution_events
        + qualifying_contribution_events
    )

    OR week_start != toMonday(week_start)

    OR first_observed_event > last_observed_event
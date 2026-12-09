SELECT *
FROM {{ ref('mart_contributor_daily') }}
WHERE
    total_events = 0
    OR total_events != bot_events + other_events
    OR actor_classification != CASE
        WHEN bot_events = total_events THEN 'bot'
        WHEN bot_events = 0 THEN 'other'
        ELSE 'mixed'
    END
    OR prs_opened > total_events
    OR prs_merged > total_events
    OR issues_opened > total_events
    OR issue_closure_events > total_events
    OR star_events > total_events
    OR push_events > total_events
    OR first_observed_event > last_observed_event

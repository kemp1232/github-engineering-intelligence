
SELECT *

FROM {{ ref('mart_repository_daily') }}

WHERE
    total_events = 0

    OR total_events != bot_events + other_events

    OR active_actors > total_events

    OR active_actors > (
        active_other_actors + active_bot_actors
    )

    OR active_other_actors > active_actors

    OR active_bot_actors > active_actors

    OR active_bot_actors > bot_events

    OR active_other_actors > other_events

    OR bot_activity_pct IS NULL

    OR bot_activity_pct < 0

    OR bot_activity_pct > 100

    OR star_events > total_events

    OR prs_opened > total_events

    OR prs_merged > total_events

    OR issues_opened > total_events

    OR issue_closure_events > total_events

    OR first_observed_event > last_observed_event

SELECT
    count() AS total_events,

    countIf(
        e.is_contribution_event
    ) AS all_contribution_events,

    countIf(
        e.is_contribution_event
        AND e.is_detected_bot
    ) AS bot_contribution_events,

    countIf(
        e.is_qualifying_contribution
    ) AS qualifying_contribution_events,

    uniqExactIf(
        e.actor_id,
        e.is_qualifying_contribution
    ) AS active_contributors,

    uniqExactIf(
        e.repo_id,
        e.is_qualifying_contribution
    ) AS active_repositories,

    countIf(
        e.is_qualifying_contribution
        AND e.is_detected_bot
    ) AS invalid_bot_contributions,

    countIf(
        e.is_qualifying_contribution
        AND NOT e.is_contribution_event
    ) AS invalid_contribution_flags

FROM github_analytics_gold.stg_github_events AS e;
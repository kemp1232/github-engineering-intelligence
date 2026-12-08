SELECT
    count() AS total_rows,

    sum(c.total_events) AS total_events,

    uniqExact(c.actor_id) AS active_actors,

    sum(c.contribution_events)
        AS all_contribution_events,

    sum(c.bot_contribution_events)
        AS bot_contribution_events,

    sum(c.qualifying_contribution_events)
        AS qualifying_contribution_events,

    uniqExactIf(
        c.actor_id,
        c.qualifying_contribution_events > 0
    ) AS active_contributors,

    uniqExactIf(
        c.repo_id,
        c.qualifying_contribution_events > 0
    ) AS repositories_with_contributions

FROM github_analytics_gold.mart_contributor_daily AS c;
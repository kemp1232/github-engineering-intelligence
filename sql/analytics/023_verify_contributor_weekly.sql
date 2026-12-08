-- Overall weekly model reconciliation
SELECT
    count() AS total_rows,
    uniqExact(w.actor_id) AS distinct_contributors,
    uniqExact(w.repo_id) AS distinct_repositories,

    sum(w.qualifying_contribution_events)
        AS qualifying_contribution_events,

    uniqExact(w.week_start) AS observed_weeks

FROM github_analytics_gold.mart_contributor_weekly AS w;


-- Weekly contributor activity
SELECT
    w.week_start,

    uniqExact(w.actor_id) AS active_contributors,

    uniqExact(w.repo_id) AS active_repositories,

    sum(w.qualifying_contribution_events)
        AS qualifying_contribution_events,

    round(
        avg(w.active_contribution_days),
        2
    ) AS avg_active_days_per_repository_actor

FROM github_analytics_gold.mart_contributor_weekly AS w

GROUP BY w.week_start

ORDER BY w.week_start;


-- Weekly repository contributor rankings
SELECT
    w.week_start,

    w.repo_id,

    argMax(
        w.repository,
        tuple(w.last_observed_event, w.repository)
    ) AS repository,

    uniqExact(w.actor_id) AS active_contributors,

    sum(w.qualifying_contribution_events)
        AS qualifying_contribution_events

FROM github_analytics_gold.mart_contributor_weekly AS w

GROUP BY
    w.week_start,
    w.repo_id

ORDER BY
    active_contributors DESC,
    w.repo_id,
    w.week_start

LIMIT 20;
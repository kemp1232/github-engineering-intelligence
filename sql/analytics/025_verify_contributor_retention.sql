-- Overall retention profile
SELECT
    count() AS total_rows,

    uniqExact(r.repo_id) AS distinct_repositories,

    uniqExact(r.week_start) AS observed_transitions,

    sum(r.previous_contributors)
        AS previous_repository_actor_pairs,

    sum(r.current_contributors)
        AS current_repository_actor_pairs,

    sum(r.retained_contributors)
        AS retained_repository_actor_pairs,

    sum(r.not_seen_previous_week)
        AS not_seen_previous_week,

    sum(r.not_seen_current_week)
        AS not_seen_current_week,

    round(
        sum(r.retained_contributors) * 100.0
        / nullIf(sum(r.previous_contributors), 0),
        2
    ) AS observed_weighted_retention_pct

FROM github_analytics_gold.mart_contributor_retention AS r;


-- Repository retention and growth rankings
SELECT
    r.week_start,
    r.repository,
    r.previous_contributors,
    r.current_contributors,
    r.retained_contributors,
    r.not_seen_previous_week,
    r.not_seen_current_week,
    r.observed_retention_pct,
    r.observed_contributor_growth_pct

FROM github_analytics_gold.mart_contributor_retention AS r

WHERE r.previous_contributors >= 5

ORDER BY
    r.retained_contributors DESC,
    r.current_contributors DESC,
    r.repo_id

LIMIT 30;


-- Verify observation boundaries
SELECT
    r.previous_week_start,
    r.week_start,
    count() AS repositories
FROM github_analytics_gold.mart_contributor_retention AS r
GROUP BY
    r.previous_week_start,
    r.week_start
ORDER BY r.week_start;
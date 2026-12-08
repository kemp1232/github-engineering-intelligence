-- Repository-level contributor retention
WITH weekly_transitions AS (

    -- Contributors active during the current week
    SELECT
        w.week_start AS week_start,
        w.repo_id,
        w.actor_id,
        1 AS active_current,
        0 AS active_previous
    FROM github_analytics_gold.mart_contributor_weekly AS w

    UNION ALL

    -- Shift previous-week activity into the following week
    SELECT
        addWeeks(w.week_start, 1) AS week_start,
        w.repo_id,
        w.actor_id,
        0 AS active_current,
        1 AS active_previous
    FROM github_analytics_gold.mart_contributor_weekly AS w

),

actor_transitions AS (

    SELECT
        week_start,
        repo_id,
        actor_id,
        max(active_current) AS active_current,
        max(active_previous) AS active_previous
    FROM weekly_transitions
    GROUP BY
        week_start,
        repo_id,
        actor_id

),

repository_retention AS (

    SELECT
        week_start,
        repo_id,

        countIf(active_previous = 1)
            AS previous_contributors,

        countIf(active_current = 1)
            AS current_contributors,

        countIf(
            active_previous = 1
            AND active_current = 1
        ) AS retained_contributors,

        countIf(
            active_previous = 0
            AND active_current = 1
        ) AS not_seen_previous_week,

        countIf(
            active_previous = 1
            AND active_current = 0
        ) AS not_seen_current_week

    FROM actor_transitions

    GROUP BY
        week_start,
        repo_id

),

repository_names AS (

    SELECT
        w.repo_id,
        argMax(
            w.repository,
            tuple(w.last_observed_event, w.repository)
        ) AS repository
    FROM github_analytics_gold.mart_contributor_weekly AS w
    GROUP BY w.repo_id

)

SELECT
    r.week_start,
    r.repo_id,
    n.repository,
    r.previous_contributors,
    r.current_contributors,
    r.retained_contributors,
    r.not_seen_previous_week,
    r.not_seen_current_week,

    round(
        r.retained_contributors * 100.0
        / nullIf(r.previous_contributors, 0),
        2
    ) AS observed_retention_pct

FROM repository_retention AS r

INNER JOIN repository_names AS n
    ON r.repo_id = n.repo_id

WHERE r.week_start = toDate('2026-11-02')

    AND r.previous_contributors >= 5

ORDER BY
    r.retained_contributors DESC,
    r.current_contributors DESC,
    r.repo_id

LIMIT 30;
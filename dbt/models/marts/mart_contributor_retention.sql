-- Grain: repository and weekly transition. Ported from 70c251c. Rows exist only for weeks
-- where both the week and the previous week are observed in repository_daily; retention
-- and growth are NULL unless both weeks have complete verified coverage.

WITH weekly_transitions AS (

    SELECT
        w.week_start AS week_start,
        w.repo_id AS repo_id,
        w.actor_id AS actor_id,
        1 AS active_current,
        0 AS active_previous
    FROM {{ ref('mart_contributor_weekly') }} AS w

    UNION ALL

    SELECT
        CAST(w.week_start + 7 AS DATE) AS week_start,
        w.repo_id AS repo_id,
        w.actor_id AS actor_id,
        0 AS active_current,
        1 AS active_previous
    FROM {{ ref('mart_contributor_weekly') }} AS w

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
        count(*) FILTER (WHERE active_previous = 1) AS previous_contributors,
        count(*) FILTER (WHERE active_current = 1) AS current_contributors,
        count(*) FILTER (WHERE active_previous = 1 AND active_current = 1)
            AS retained_contributors,
        count(*) FILTER (WHERE active_previous = 0 AND active_current = 1)
            AS not_seen_previous_week,
        count(*) FILTER (WHERE active_previous = 1 AND active_current = 0)
            AS not_seen_current_week
    FROM actor_transitions
    GROUP BY
        week_start,
        repo_id

),

repository_names AS (

    SELECT
        repo_id,
        first(repository ORDER BY last_observed_event DESC, repository DESC) AS repository
    FROM {{ ref('mart_contributor_weekly') }}
    GROUP BY repo_id

),

observed_weeks AS (

    SELECT DISTINCT
        {{ week_of('event_date') }} AS week_start
    FROM {{ ref('mart_repository_daily') }}

),

retention_metrics AS (

    SELECT
        r.week_start AS week_start,
        CAST(r.week_start - 7 AS DATE) AS previous_week_start,
        r.repo_id AS repo_id,
        n.repository AS repository,
        r.previous_contributors,
        r.current_contributors,
        r.retained_contributors,
        r.not_seen_previous_week,
        r.not_seen_current_week,
        round(
            CAST(r.retained_contributors AS DOUBLE) * 100
            / nullif(r.previous_contributors, 0),
            2
        ) AS observed_retention_pct,
        round(
            CAST(r.current_contributors - r.previous_contributors AS DOUBLE) * 100
            / nullif(r.previous_contributors, 0),
            2
        ) AS observed_contributor_growth_pct,
        coalesce(previous_coverage.verified_loaded_pct, 0.0) AS previous_week_coverage_pct,
        coalesce(current_coverage.verified_loaded_pct, 0.0) AS current_week_coverage_pct,
        (
            coalesce(previous_coverage.is_complete, false)
            AND coalesce(current_coverage.is_complete, false)
        ) AS has_complete_coverage

    FROM repository_retention AS r

    INNER JOIN repository_names AS n
        ON r.repo_id = n.repo_id

    LEFT JOIN {{ ref('mart_weekly_coverage') }} AS current_coverage
        ON r.week_start = current_coverage.week_start

    LEFT JOIN {{ ref('mart_weekly_coverage') }} AS previous_coverage
        ON CAST(r.week_start - 7 AS DATE) = previous_coverage.week_start

    WHERE r.week_start IN (SELECT week_start FROM observed_weeks)
        AND CAST(r.week_start - 7 AS DATE) IN (SELECT week_start FROM observed_weeks)

)

SELECT
    m.week_start,
    m.previous_week_start,
    m.repo_id,
    m.repository,
    m.previous_contributors,
    m.current_contributors,
    m.retained_contributors,
    m.not_seen_previous_week,
    m.not_seen_current_week,
    m.observed_retention_pct,
    m.observed_contributor_growth_pct,
    m.previous_week_coverage_pct,
    m.current_week_coverage_pct,
    m.has_complete_coverage,
    CASE
        WHEN NOT m.has_complete_coverage THEN 'insufficient_coverage'
        WHEN m.previous_contributors = 0 THEN 'no_previous_contributors'
        ELSE 'coverage_eligible'
    END AS reporting_status,
    CASE WHEN m.has_complete_coverage THEN m.observed_retention_pct END
        AS coverage_eligible_retention_pct,
    CASE WHEN m.has_complete_coverage THEN m.observed_contributor_growth_pct END
        AS coverage_eligible_growth_pct

FROM retention_metrics AS m

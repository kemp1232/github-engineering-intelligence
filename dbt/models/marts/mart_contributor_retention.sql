{{
    config(
        materialized='table',
        engine='MergeTree()',
        order_by=['repo_id', 'week_start'],
        partition_by=['week_start']
    )
}}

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
        addWeeks(w.week_start, 1) AS week_start,
        w.repo_id AS repo_id,
        w.actor_id AS actor_id,
        0 AS active_current,
        1 AS active_previous
    FROM {{ ref('mart_contributor_weekly') }} AS w

),

actor_transitions AS (

    SELECT
        t.week_start AS week_start,
        t.repo_id AS repo_id,
        t.actor_id AS actor_id,

        max(t.active_current) AS active_current,
        max(t.active_previous) AS active_previous

    FROM weekly_transitions AS t

    GROUP BY
        t.week_start,
        t.repo_id,
        t.actor_id

),

repository_retention AS (

    SELECT
        a.week_start AS week_start,
        a.repo_id AS repo_id,

        countIf(a.active_previous = 1)
            AS previous_contributors,

        countIf(a.active_current = 1)
            AS current_contributors,

        countIf(
            a.active_previous = 1
            AND a.active_current = 1
        ) AS retained_contributors,

        countIf(
            a.active_previous = 0
            AND a.active_current = 1
        ) AS not_seen_previous_week,

        countIf(
            a.active_previous = 1
            AND a.active_current = 0
        ) AS not_seen_current_week

    FROM actor_transitions AS a

    GROUP BY
        a.week_start,
        a.repo_id

),

repository_names AS (

    SELECT
        w.repo_id AS repo_id,

        argMax(
            w.repository,
            tuple(w.last_observed_event, w.repository)
        ) AS repository

    FROM {{ ref('mart_contributor_weekly') }} AS w

    GROUP BY w.repo_id

),

observed_weeks AS (

    SELECT DISTINCT
        toMonday(event_date) AS week_start

    FROM {{ ref('mart_repository_daily') }}

),

retention_metrics AS (

    SELECT
        r.week_start AS week_start,

        addWeeks(r.week_start, -1)
            AS previous_week_start,

        r.repo_id AS repo_id,

        n.repository AS repository,

        r.previous_contributors
            AS previous_contributors,

        r.current_contributors
            AS current_contributors,

        r.retained_contributors
            AS retained_contributors,

        r.not_seen_previous_week
            AS not_seen_previous_week,

        r.not_seen_current_week
            AS not_seen_current_week,

        round(
            r.retained_contributors * 100.0
            / nullIf(r.previous_contributors, 0),
            2
        ) AS observed_retention_pct,

        round(
            (
                toInt64(r.current_contributors)
                - toInt64(r.previous_contributors)
            ) * 100.0
            / nullIf(r.previous_contributors, 0),
            2
        ) AS observed_contributor_growth_pct,

        ifNull(
            previous_coverage.verified_loaded_pct,
            0.0
        ) AS previous_week_coverage_pct,

        ifNull(
            current_coverage.verified_loaded_pct,
            0.0
        ) AS current_week_coverage_pct,

        (
            ifNull(previous_coverage.is_complete, 0) = 1

            AND

            ifNull(current_coverage.is_complete, 0) = 1

        ) AS has_complete_coverage

    FROM repository_retention AS r

    INNER JOIN repository_names AS n
        ON r.repo_id = n.repo_id

    LEFT JOIN {{ ref('mart_weekly_coverage') }}
        AS current_coverage
        ON r.week_start = current_coverage.week_start

    LEFT JOIN {{ ref('mart_weekly_coverage') }}
        AS previous_coverage
        ON addWeeks(r.week_start, -1)
            = previous_coverage.week_start

    WHERE r.week_start IN (
        SELECT week_start
        FROM observed_weeks
    )

    AND addWeeks(r.week_start, -1) IN (
        SELECT week_start
        FROM observed_weeks
    )

)

SELECT
    m.week_start AS week_start,

    m.previous_week_start AS previous_week_start,

    m.repo_id AS repo_id,

    m.repository AS repository,

    m.previous_contributors AS previous_contributors,

    m.current_contributors AS current_contributors,

    m.retained_contributors AS retained_contributors,

    m.not_seen_previous_week AS not_seen_previous_week,

    m.not_seen_current_week AS not_seen_current_week,

    m.observed_retention_pct AS observed_retention_pct,

    m.observed_contributor_growth_pct
        AS observed_contributor_growth_pct,

    m.previous_week_coverage_pct
        AS previous_week_coverage_pct,

    m.current_week_coverage_pct
        AS current_week_coverage_pct,

    m.has_complete_coverage AS has_complete_coverage,

    multiIf(
        NOT m.has_complete_coverage,
        'insufficient_coverage',

        m.previous_contributors = 0,
        'no_previous_contributors',

        'coverage_eligible'
    ) AS reporting_status,

    if(
        m.has_complete_coverage,
        m.observed_retention_pct,
        NULL
    ) AS coverage_eligible_retention_pct,

    if(
        m.has_complete_coverage,
        m.observed_contributor_growth_pct,
        NULL
    ) AS coverage_eligible_growth_pct

FROM retention_metrics AS m
-- Grain: UTC date inside the dashboard window. Dates without data are absent (never 0).

WITH w AS (

    SELECT window_start, data_end FROM {{ ref('int_data_window') }}

),

repos AS (

    SELECT
        d.event_date,
        CAST(sum(d.total_events) AS BIGINT) AS total_events,
        count(*) AS active_repositories,
        CAST(sum(d.bot_events) AS BIGINT) AS bot_events,
        CAST(sum(d.prs_opened) AS BIGINT) AS prs_opened,
        CAST(sum(d.prs_merged) AS BIGINT) AS prs_merged,
        CAST(sum(d.issues_opened) AS BIGINT) AS issues_opened,
        CAST(sum(d.issue_closure_events) AS BIGINT) AS issues_closed,
        CAST(sum(d.star_events) AS BIGINT) AS stars,
        CAST(sum(d.fork_events) AS BIGINT) AS forks,
        CAST(sum(d.release_events) AS BIGINT) AS releases
    FROM {{ ref('mart_repository_daily') }} AS d
    CROSS JOIN w
    WHERE d.event_date BETWEEN w.window_start AND w.data_end
    GROUP BY d.event_date

),

actors AS (

    SELECT
        c.event_date,
        count(DISTINCT c.actor_id) AS active_actors,
        count(DISTINCT c.actor_id) FILTER (WHERE c.other_events > 0) AS active_human_actors
    FROM {{ ref('mart_contributor_daily') }} AS c
    CROSS JOIN w
    WHERE c.event_date BETWEEN w.window_start AND w.data_end
    GROUP BY c.event_date

)

SELECT
    r.event_date AS date,
    r.total_events,
    r.active_repositories,
    a.active_actors,
    a.active_human_actors,
    r.bot_events,
    r.prs_opened,
    r.prs_merged,
    r.issues_opened,
    r.issues_closed,
    r.stars,
    r.forks,
    r.releases

FROM repos AS r
INNER JOIN actors AS a
    ON r.event_date = a.event_date

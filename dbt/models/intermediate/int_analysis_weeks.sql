-- The most recent weeks (ending with the week of data_end) used by repository health and
-- training, with their verified coverage. Weeks without coverage rows are 'missing'.

{% set weeks = [var('health')['window_weeks'], var('training')['window_weeks']] | max %}

WITH series AS (

    SELECT
        CAST(w.data_end_week - CAST(7 * r.i AS INTEGER) AS DATE) AS week_start,
        CAST(r.i AS INTEGER) AS weeks_back
    FROM {{ ref('int_data_window') }} AS w
    CROSS JOIN (SELECT range AS i FROM range(0, {{ weeks }})) AS r
    WHERE w.data_end_week IS NOT NULL

)

SELECT
    s.week_start,
    s.weeks_back,
    coalesce(c.is_complete, false) AS is_complete,
    coalesce(c.verified_coverage_status, 'missing') AS coverage_status,
    coalesce(c.verified_loaded_pct, 0.0) AS verified_loaded_pct

FROM series AS s
LEFT JOIN {{ ref('mart_weekly_coverage') }} AS c
    ON s.week_start = c.week_start

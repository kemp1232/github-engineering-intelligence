-- One row describing the analysed period, derived from the data (never the wall clock),
-- so a full rebuild and an incremental run over the same data use the same windows.

{% set d = var('dashboard') %}
{% set weeks = [var('health')['window_weeks'], var('training')['window_weeks']] | max %}

WITH bounds AS (

    SELECT
        min(event_date) AS data_start,
        max(event_date) AS data_end
    FROM {{ ref('mart_repository_daily') }}

)

SELECT
    data_start,
    data_end,
    CAST(data_end - {{ d['window_days'] - 1 }} AS DATE) AS window_start,
    CAST(data_end - {{ var('gold')['lifecycle_lookback_days'] }} AS DATE) AS lifecycle_cutoff,
    {{ week_of('data_end') }} AS data_end_week,
    CAST({{ week_of('data_end') }} - {{ 7 * (weeks - 1) }} AS DATE) AS analysis_start_week,
    least(
        CAST(data_end - {{ d['window_days'] - 1 }} AS DATE),
        CAST({{ week_of('data_end') }} - {{ 7 * (weeks - 1) }} AS DATE)
    ) AS analysis_start

FROM bounds

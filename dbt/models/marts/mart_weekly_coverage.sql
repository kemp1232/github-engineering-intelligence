{{
    config(
        materialized='table',
        engine='MergeTree()',
        order_by=['week_start']
    )
}}

SELECT
    c.week_start,

    c.expected_hours,

    c.ingested_hours,

    c.transformed_hours,

    c.loaded_candidate_hours,

    c.verified_loaded_hours,

    c.expected_hours - c.verified_loaded_hours
        AS unverified_hours,

    c.coverage_pct AS candidate_coverage_pct,

    c.verified_loaded_pct,

    c.coverage_status AS candidate_coverage_status,

    multiIf(
        c.verified_loaded_hours = c.expected_hours,
        'complete',

        c.verified_loaded_hours = 0,
        'missing',

        'partial'
    ) AS verified_coverage_status,

    (
        c.verified_loaded_hours = c.expected_hours
    ) AS is_complete,

    c.published_at

FROM {{ source('silver', 'archive_coverage') }} AS c
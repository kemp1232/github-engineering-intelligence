SELECT *
FROM {{ ref('mart_weekly_coverage') }}

WHERE expected_hours != 168

    OR week_start != toMonday(week_start)

    OR ingested_hours > expected_hours

    OR transformed_hours > expected_hours

    OR loaded_candidate_hours > ingested_hours

    OR loaded_candidate_hours > transformed_hours

    OR verified_loaded_hours > loaded_candidate_hours

    OR unverified_hours + verified_loaded_hours
        != expected_hours

    OR verified_loaded_pct < 0

    OR verified_loaded_pct > 100

    OR abs(
        verified_loaded_pct
        - round(
            verified_loaded_hours * 100.0
            / nullIf(expected_hours, 0),
            2
        )
    ) > 0.000001

    OR is_complete != (
        verified_loaded_hours = expected_hours
    )

    OR verified_coverage_status != multiIf(
        verified_loaded_hours = expected_hours,
        'complete',

        verified_loaded_hours = 0,
        'missing',

        'partial'
    )
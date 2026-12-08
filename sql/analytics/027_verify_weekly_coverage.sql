-- Weekly coverage breakdown
SELECT
    w.week_start,
    w.expected_hours,
    w.ingested_hours,
    w.transformed_hours,
    w.loaded_candidate_hours,
    w.verified_loaded_hours,
    w.unverified_hours,
    w.verified_loaded_pct,
    w.verified_coverage_status,
    w.is_complete
FROM github_analytics_gold.mart_weekly_coverage AS w
ORDER BY w.week_start;


-- Overall coverage summary
SELECT
    count() AS total_weeks,
    countIf(w.is_complete) AS complete_weeks,
    countIf(NOT w.is_complete) AS incomplete_weeks,

    sum(w.expected_hours) AS expected_hours,

    sum(w.verified_loaded_hours)
        AS verified_loaded_hours

FROM github_analytics_gold.mart_weekly_coverage AS w;
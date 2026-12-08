-- Verify published coverage

SELECT
    week_start,
    expected_hours,
    ingested_hours,
    transformed_hours,
    loaded_candidate_hours,
    verified_loaded_hours,
    coverage_pct,
    verified_loaded_pct,
    coverage_status,
    published_at
FROM github_analytics.archive_coverage
ORDER BY week_start;


-- Verify unique grain

SELECT
    count() AS total_rows,
    uniqExact(week_start) AS unique_weeks
FROM github_analytics.archive_coverage;


-- Verify staging cleanup

SELECT
    count() AS staging_rows
FROM github_analytics.archive_coverage_staging;
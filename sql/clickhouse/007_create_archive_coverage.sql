CREATE TABLE IF NOT EXISTS
    github_analytics.archive_coverage
(
    week_start Date,

    expected_hours UInt16,

    ingested_hours UInt16,

    transformed_hours UInt16,

    loaded_candidate_hours UInt16,

    verified_loaded_hours UInt16,

    coverage_pct Float64,

    verified_loaded_pct Float64,

    coverage_status LowCardinality(String),

    published_at DateTime64(6, 'UTC'),

    CONSTRAINT valid_expected_hours
        CHECK expected_hours = 168,

    CONSTRAINT valid_week_start
        CHECK week_start = toMonday(week_start),

    CONSTRAINT valid_ingested_hours
        CHECK ingested_hours <= expected_hours,

    CONSTRAINT valid_transformed_hours
        CHECK transformed_hours <= expected_hours,

    CONSTRAINT valid_candidate_hours
        CHECK loaded_candidate_hours <= ingested_hours
            AND loaded_candidate_hours <= transformed_hours,

    CONSTRAINT valid_verified_hours
        CHECK verified_loaded_hours <= loaded_candidate_hours,

    CONSTRAINT valid_coverage_percentage
        CHECK coverage_pct BETWEEN 0 AND 100,

    CONSTRAINT valid_verified_percentage
        CHECK verified_loaded_pct BETWEEN 0 AND 100,

    CONSTRAINT valid_coverage_status
        CHECK coverage_status IN (
            'complete',
            'partial',
            'missing'
        )
)
ENGINE = MergeTree()
ORDER BY week_start;


CREATE TABLE IF NOT EXISTS
    github_analytics.archive_coverage_staging

AS github_analytics.archive_coverage;
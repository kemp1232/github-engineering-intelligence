GRANT SELECT
ON github_analytics_gold.mart_contributor_weekly
TO gei_metabase;

GRANT SELECT
ON github_analytics_gold.mart_contributor_retention
TO gei_metabase;

GRANT SELECT
ON github_analytics_gold.mart_weekly_coverage
TO gei_metabase;

SHOW GRANTS FOR gei_metabase;
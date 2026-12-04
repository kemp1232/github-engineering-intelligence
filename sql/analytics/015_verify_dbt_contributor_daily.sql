
-- 1. Verify grain and business metrics

SELECT
    count() AS gold_rows,

    uniqExact(
        tuple(event_date, repo_id, actor_id)
    ) AS unique_grain,

    uniqExact(repo_id) AS unique_repositories,

    uniqExact(actor_id) AS unique_actors,

    sum(total_events) AS summed_events,

    sum(bot_events) AS summed_bot_events,

    sum(other_events) AS summed_other_events,

    sum(prs_opened) AS summed_prs_opened,

    sum(prs_merged) AS summed_prs_merged,

    sum(issues_opened) AS summed_issues_opened,

    sum(issue_closure_events)
        AS summed_issue_closure_events,

    sum(star_events) AS summed_star_events

FROM github_analytics_gold.mart_contributor_daily;


-- 2. Classification distribution

SELECT
    actor_classification,
    count() AS contributor_daily_rows,
    uniqExact(actor_id) AS observed_actors,
    sum(total_events) AS summed_events

FROM github_analytics_gold.mart_contributor_daily

GROUP BY actor_classification

ORDER BY summed_events DESC;


-- 3. Verify physical storage

SELECT
    name,
    engine,
    partition_key,
    sorting_key,
    total_rows,

    formatReadableSize(total_bytes)
        AS storage_size

FROM system.tables

WHERE database = 'github_analytics_gold'
    AND name = 'mart_contributor_daily';


-- 4. Verify daily partitions

SELECT
    partition,
    sum(rows) AS stored_rows,

    formatReadableSize(sum(bytes_on_disk))
        AS storage_size

FROM system.parts

WHERE database = 'github_analytics_gold'
    AND table = 'mart_contributor_daily'
    AND active

GROUP BY partition

ORDER BY partition;

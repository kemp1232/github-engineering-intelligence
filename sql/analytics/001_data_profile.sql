
-- 1. Dataset overview

SELECT
    count() AS total_events,
    uniqExact(event_id) AS unique_events,
    uniqExact(repo_id) AS repositories,
    uniqExact(actor_id) AS contributors,
    min(event_at) AS earliest_event,
    max(event_at) AS latest_event
FROM github_analytics.github_events;


-- 2. Event type distribution

SELECT
    event_type,
    count() AS total_events,
    round(
        count() * 100.0 / sum(count()) OVER (),
        2
    ) AS percentage
FROM github_analytics.github_events
GROUP BY event_type
ORDER BY total_events DESC;


-- 3. Daily activity

SELECT
    event_date,
    count() AS total_events,
    uniqExact(repo_id) AS active_repositories,
    uniqExact(actor_id) AS active_contributors
FROM github_analytics.github_events
GROUP BY event_date
ORDER BY event_date;


-- 4. Pull request actions

SELECT
    action,
    count() AS total_events,
    uniqExact(pr_id) AS unique_pull_requests
FROM github_analytics.github_events
WHERE event_type = 'PullRequestEvent'
GROUP BY action
ORDER BY total_events DESC;


-- 5. Issue actions

SELECT
    action,
    count() AS total_events,
    uniqExact(issue_id) AS unique_issues
FROM github_analytics.github_events
WHERE event_type = 'IssuesEvent'
GROUP BY action
ORDER BY total_events DESC;


-- 6. Pull request field completeness

SELECT
    count() AS total_pr_events,
    count(pr_id) AS has_pr_id,
    count(pr_number) AS has_pr_number,
    count(pr_state) AS has_pr_state,
    count(pr_merged) AS has_pr_merged,
    count(pr_created_at) AS has_created_at,
    count(pr_closed_at) AS has_closed_at,
    count(pr_merged_at) AS has_merged_at
FROM github_analytics.github_events
WHERE event_type = 'PullRequestEvent';


-- 7. Issue field completeness

SELECT
    count() AS total_issue_events,
    count(issue_id) AS has_issue_id,
    count(issue_number) AS has_issue_number,
    count(issue_state) AS has_issue_state,
    count(issue_created_at) AS has_created_at,
    count(issue_closed_at) AS has_closed_at
FROM github_analytics.github_events
WHERE event_type = 'IssuesEvent';


-- 8. Most active repositories

SELECT
    repo_id,
    argMax(repo_name, event_at) AS repository,
    count() AS total_events,
    uniqExact(actor_id) AS contributors,
    countIf(event_type = 'PushEvent') AS pushes,
    countIf(event_type = 'WatchEvent') AS stars,
    countIf(event_type = 'PullRequestEvent') AS pr_events,
    countIf(event_type = 'IssuesEvent') AS issue_events
FROM github_analytics.github_events
GROUP BY repo_id
ORDER BY total_events DESC
LIMIT 10;


-- 9. Hourly data coverage

SELECT
    event_date,
    event_hour,
    count() AS total_events
FROM github_analytics.github_events
GROUP BY
    event_date,
    event_hour
ORDER BY
    event_date,
    event_hour;

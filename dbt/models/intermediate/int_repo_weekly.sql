-- Repository activity per week of the analysis window (all weeks, complete or not).

WITH weeks AS (

    SELECT * FROM {{ ref('int_analysis_weeks') }}

),

daily AS (

    SELECT
        {{ week_of('d.event_date') }} AS week_start,
        d.repo_id,
        CAST(sum(d.total_events) AS BIGINT) AS total_events,
        CAST(sum(d.other_events) AS BIGINT) AS other_events,
        CAST(sum(d.bot_events) AS BIGINT) AS bot_events,
        CAST(sum(d.prs_opened) AS BIGINT) AS prs_opened,
        CAST(sum(d.prs_merged) AS BIGINT) AS prs_merged,
        CAST(sum(d.pr_review_events + d.pr_review_comments) AS BIGINT) AS review_events,
        CAST(sum(d.issues_opened) AS BIGINT) AS issues_opened,
        CAST(sum(d.issue_closure_events) AS BIGINT) AS issue_closure_events,
        CAST(sum(d.star_events) AS BIGINT) AS star_events,
        CAST(sum(d.fork_events) AS BIGINT) AS fork_events
    FROM {{ ref('mart_repository_daily') }} AS d
    WHERE d.event_date >= (SELECT min(week_start) FROM weeks)
    GROUP BY ALL

),

contributors AS (

    SELECT
        week_start,
        repo_id,
        count(*) AS qualifying_contributors,
        CAST(sum(qualifying_contribution_events) AS BIGINT) AS qualifying_contribution_events
    FROM {{ ref('mart_contributor_weekly') }}
    WHERE week_start >= (SELECT min(week_start) FROM weeks)
    GROUP BY ALL

)

SELECT
    d.week_start,
    d.repo_id,
    d.total_events,
    d.other_events,
    d.bot_events,
    d.prs_opened,
    d.prs_merged,
    d.review_events,
    d.issues_opened,
    d.issue_closure_events,
    d.star_events,
    d.fork_events,
    coalesce(c.qualifying_contributors, 0) AS qualifying_contributors,
    coalesce(c.qualifying_contribution_events, 0) AS qualifying_contribution_events,
    w.is_complete,
    w.weeks_back

FROM daily AS d
INNER JOIN weeks AS w
    ON d.week_start = w.week_start
LEFT JOIN contributors AS c
    ON d.week_start = c.week_start
    AND d.repo_id = c.repo_id

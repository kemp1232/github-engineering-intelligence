-- Grain: UTC date inside the dashboard window.

SELECT
    d.event_date AS date,
    CAST(sum(d.prs_opened) AS BIGINT) AS prs_opened,
    CAST(sum(d.prs_merged) AS BIGINT) AS prs_merged,
    CAST(sum(d.pr_closed_events) AS BIGINT) AS pr_closed_events,
    CAST(sum(d.pr_reopened_events) AS BIGINT) AS pr_reopened_events,
    CAST(sum(d.issues_opened) AS BIGINT) AS issues_opened,
    CAST(sum(d.issue_closure_events) AS BIGINT) AS issue_closure_events,
    CAST(sum(d.issue_reopened_events) AS BIGINT) AS issue_reopened_events,
    CAST(sum(d.pr_review_events) AS BIGINT) AS pr_review_events,
    CAST(sum(d.issue_comments) AS BIGINT) AS issue_comments

FROM {{ ref('mart_repository_daily') }} AS d
CROSS JOIN {{ ref('int_data_window') }} AS w

WHERE d.event_date BETWEEN w.window_start AND w.data_end

GROUP BY d.event_date

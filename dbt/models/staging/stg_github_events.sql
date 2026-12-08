
WITH source_events AS (

    SELECT
        event_id,
        CAST(event_type AS String) AS event_type,
        event_at,
        event_date,
        event_hour,
        is_public,

        actor_id,
        actor_login,

        repo_id,
        repo_name,

        org_id,
        org_login,

        CAST(action AS Nullable(String)) AS action,

        issue_id,
        issue_number,
        CAST(issue_state AS Nullable(String)) AS issue_state,
        issue_created_at,
        issue_closed_at,

        pr_id,
        pr_number,
        CAST(pr_state AS Nullable(String)) AS pr_state,
        pr_merged,
        pr_created_at,
        pr_closed_at,
        pr_merged_at,

        source_file

    FROM {{ source('silver', 'github_events') }}

),

classified AS (

    SELECT
        *,

        endsWith(
            lower(ifNull(actor_login, '')),
            '[bot]'
        ) AS is_detected_bot,

        (
            ifNull(actor_login, '') = ''
        ) AS is_missing_actor_login,

        (
            event_type = 'WatchEvent'
            AND ifNull(action, '') = 'started'
        ) AS is_star_event,

        (
            event_type = 'ForkEvent'
        ) AS is_fork_event,

        (
            event_type = 'PushEvent'
        ) AS is_push_event,

        (
            event_type = 'PullRequestEvent'
            AND ifNull(action, '') = 'opened'
        ) AS is_pr_opened,

        (
            event_type = 'PullRequestEvent'
            AND ifNull(action, '') = 'merged'
        ) AS is_pr_merged,

        (
            event_type = 'PullRequestEvent'
            AND ifNull(action, '') = 'closed'
        ) AS is_pr_closed,

        (
            event_type = 'PullRequestEvent'
            AND ifNull(action, '') = 'reopened'
        ) AS is_pr_reopened,

        (
            event_type = 'IssuesEvent'
            AND ifNull(action, '') = 'opened'
        ) AS is_issue_opened,

        (
            event_type = 'IssuesEvent'
            AND ifNull(action, '') = 'closed'
        ) AS is_issue_closed,

        (
            event_type = 'IssuesEvent'
            AND ifNull(action, '') = 'reopened'
        ) AS is_issue_reopened,

        (
            event_type = 'IssueCommentEvent'
        ) AS is_issue_comment,

        (
            event_type = 'PullRequestReviewEvent'
        ) AS is_pr_review,

        (
            event_type = 'PullRequestReviewCommentEvent'
        ) AS is_pr_review_comment,

        (
            event_type = 'ReleaseEvent'
        ) AS is_release_event,
        (
            event_type IN (
                'PushEvent',
                'PullRequestEvent',
                'PullRequestReviewEvent',
                'PullRequestReviewCommentEvent',
                'IssuesEvent',
                'IssueCommentEvent',
                'ReleaseEvent'
            )
        ) AS is_contribution_event,

        (
            is_contribution_event
            AND NOT is_detected_bot
        ) AS is_qualifying_contribution

    FROM source_events

)

SELECT *
FROM classified

{{
    config(
        materialized='incremental',
        incremental_strategy='insert_overwrite',
        engine='MergeTree()',
        order_by=['repo_id', 'event_date'],
        partition_by=['event_date']
    )
}}

WITH repository_daily AS (

    SELECT
        event_date,
        repo_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        count() AS total_events,

        uniqExact(actor_id)
            AS active_actors,

        uniqExactIf(
            actor_id,
            NOT is_detected_bot
        ) AS active_other_actors,

        uniqExactIf(
            actor_id,
            is_detected_bot
        ) AS active_bot_actors,

        countIf(is_detected_bot)
            AS bot_events,

        countIf(NOT is_detected_bot)
            AS other_events,

        countIf(is_star_event)
            AS star_events,

        countIf(is_fork_event)
            AS fork_events,

        countIf(is_push_event)
            AS push_events,

        countIf(is_pr_opened)
            AS prs_opened,

        countIf(is_pr_merged)
            AS prs_merged,

        countIf(is_pr_closed)
            AS pr_closed_events,

        countIf(is_pr_reopened)
            AS pr_reopened_events,

        countIf(is_issue_opened)
            AS issues_opened,

        countIf(is_issue_closed)
            AS issue_closure_events,

        countIf(is_issue_reopened)
            AS issue_reopened_events,

        countIf(is_issue_comment)
            AS issue_comments,

        countIf(is_pr_review)
            AS pr_review_events,

        countIf(is_pr_review_comment)
            AS pr_review_comments,

        countIf(is_release_event)
            AS release_events,

        min(event_at)
            AS first_observed_event,

        max(event_at)
            AS last_observed_event

    FROM {{ ref('stg_github_events') }}

    {{ incremental_event_dates() }}

    GROUP BY
        event_date,
        repo_id

)

SELECT
    *,

    round(
        bot_events * 100.0
        / nullIf(total_events, 0),
        2
    ) AS bot_activity_pct

FROM repository_daily

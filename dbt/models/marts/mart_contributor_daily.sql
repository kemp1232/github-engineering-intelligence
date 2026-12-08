{{
    config(
        materialized='incremental',
        incremental_strategy='insert_overwrite',
        engine='MergeTree()',
        order_by=[
            'repo_id',
            'actor_id',
            'event_date'
        ],
        partition_by=['event_date']
    )
}}

WITH contributor_daily AS (

    SELECT
        event_date,
        repo_id,
        actor_id,

        argMax(
            repo_name,
            tuple(event_at, event_id)
        ) AS repository,

        argMax(
            tuple(actor_login),
            tuple(event_at, event_id)
        ).1 AS actor,

        count() AS total_events,

        countIf(is_detected_bot)
            AS bot_events,

        countIf(NOT is_detected_bot)
            AS other_events,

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

        countIf(is_star_event)
            AS star_events,

        countIf(is_fork_event)
            AS fork_events,

        countIf(is_push_event)
            AS push_events,

        countIf(is_release_event)
            AS release_events,
        countIf(
            is_contribution_event
        ) AS contribution_events,

        countIf(
            is_contribution_event AND is_detected_bot
        ) AS bot_contribution_events,

        countIf(
            is_qualifying_contribution
        ) AS qualifying_contribution_events,

        min(event_at)
            AS first_observed_event,

        max(event_at)
            AS last_observed_event

    FROM {{ ref('stg_github_events') }}

    {{ incremental_event_dates() }}

    GROUP BY
        event_date,
        repo_id,
        actor_id

)

SELECT
    *,

    multiIf(
        bot_events = total_events, 'bot',
        bot_events = 0, 'other',
        'mixed'
    ) AS actor_classification

FROM contributor_daily

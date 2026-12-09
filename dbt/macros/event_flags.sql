{#
    Event classification flags shared by stg_github_events and int_lifecycle_events.
    Ported from stg_github_events.sql (70c251c). PR merges are detected with
    action = 'merged': current GH Archive payloads carry only pull_request.id/number,
    so pr_merged / pr_*_at are always NULL (plan C1).
#}

{% macro contribution_event_types() -%}
    ('PushEvent', 'PullRequestEvent', 'PullRequestReviewEvent',
     'PullRequestReviewCommentEvent', 'IssuesEvent', 'IssueCommentEvent', 'ReleaseEvent')
{%- endmacro %}

{% macro is_detected_bot_expr() -%}
    suffix(lower(coalesce(actor_login, '')), '[bot]')
{%- endmacro %}

{% macro event_flags() %}
        {{ is_detected_bot_expr() }} AS is_detected_bot,
        coalesce(actor_login, '') = '' AS is_missing_actor_login,
        (event_type = 'WatchEvent' AND coalesce(action, '') = 'started') AS is_star_event,
        coalesce(event_type = 'ForkEvent', false) AS is_fork_event,
        coalesce(event_type = 'PushEvent', false) AS is_push_event,
        (event_type = 'PullRequestEvent' AND coalesce(action, '') = 'opened') AS is_pr_opened,
        (event_type = 'PullRequestEvent' AND coalesce(action, '') = 'merged') AS is_pr_merged,
        (event_type = 'PullRequestEvent' AND coalesce(action, '') = 'closed') AS is_pr_closed,
        (event_type = 'PullRequestEvent' AND coalesce(action, '') = 'reopened') AS is_pr_reopened,
        (event_type = 'IssuesEvent' AND coalesce(action, '') = 'opened') AS is_issue_opened,
        (event_type = 'IssuesEvent' AND coalesce(action, '') = 'closed') AS is_issue_closed,
        (event_type = 'IssuesEvent' AND coalesce(action, '') = 'reopened') AS is_issue_reopened,
        coalesce(event_type = 'IssueCommentEvent', false) AS is_issue_comment,
        coalesce(event_type = 'PullRequestReviewEvent', false) AS is_pr_review,
        coalesce(event_type = 'PullRequestReviewCommentEvent', false) AS is_pr_review_comment,
        coalesce(event_type = 'ReleaseEvent', false) AS is_release_event,
        coalesce(event_type IN {{ contribution_event_types() }}, false) AS is_contribution_event,
        (
            coalesce(event_type IN {{ contribution_event_types() }}, false)
            AND NOT {{ is_detected_bot_expr() }}
        ) AS is_qualifying_contribution
{% endmacro %}

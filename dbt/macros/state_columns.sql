{#
    Column order of the persisted Gold state datasets. Must match
    src/github_engineering_intelligence/gold/state.py STATE_SPECS (checked after every
    build by the Python runner).
#}

{% macro state_columns(name) -%}
    {%- if name == 'repository_daily' -%}
        {{ return([
            'event_date', 'repo_id', 'repository', 'total_events', 'active_actors',
            'active_other_actors', 'active_bot_actors', 'bot_events', 'other_events',
            'star_events', 'fork_events', 'push_events', 'prs_opened', 'prs_merged',
            'pr_closed_events', 'pr_reopened_events', 'issues_opened', 'issue_closure_events',
            'issue_reopened_events', 'issue_comments', 'pr_review_events', 'pr_review_comments',
            'release_events', 'first_observed_event', 'last_observed_event', 'bot_activity_pct'
        ]) }}
    {%- elif name == 'contributor_daily' -%}
        {{ return([
            'event_date', 'repo_id', 'actor_id', 'repository', 'actor', 'total_events',
            'bot_events', 'other_events', 'prs_opened', 'prs_merged', 'pr_closed_events',
            'pr_reopened_events', 'issues_opened', 'issue_closure_events',
            'issue_reopened_events', 'issue_comments', 'pr_review_events', 'pr_review_comments',
            'star_events', 'fork_events', 'push_events', 'release_events', 'contribution_events',
            'bot_contribution_events', 'qualifying_contribution_events', 'first_observed_event',
            'last_observed_event', 'actor_classification'
        ]) }}
    {%- elif name == 'lifecycle_events' -%}
        {{ return([
            'event_id', 'event_type', 'action', 'event_at', 'event_date', 'repo_id', 'repo_name',
            'actor_id', 'actor_login', 'issue_id', 'issue_number', 'issue_state',
            'issue_created_at', 'issue_closed_at', 'pr_id', 'pr_number'
        ]) }}
    {%- elif name == 'event_type_daily' -%}
        {{ return(['event_date', 'event_type', 'events', 'actors', 'repositories']) }}
    {%- else -%}
        {{ exceptions.raise_compiler_error("unknown state dataset " ~ name) }}
    {%- endif -%}
{%- endmacro %}

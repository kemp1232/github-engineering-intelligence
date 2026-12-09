{#
    Replaces incremental_event_dates.sql (ClickHouse insert_overwrite). Every strategy runs
    the same SQL: rows of affected dates are recomputed from Silver, all other dates come
    from the persisted Gold state (inputs.state_*).
#}

{% macro is_affected(column='event_date') -%}
    {{ column }} IN (SELECT event_date FROM {{ source('inputs', 'affected_dates') }})
{%- endmacro %}

{% macro not_affected(column='event_date') -%}
    {{ column }} NOT IN (SELECT event_date FROM {{ source('inputs', 'affected_dates') }})
{%- endmacro %}

{% macro week_of(column) -%}
    CAST(date_trunc('week', {{ column }}) AS DATE)
{%- endmacro %}

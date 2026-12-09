{#
    Transparent scoring helpers for repository health and training momentum
    (docs/metric-definitions.md). Scores are 100 * sum(weight * component) / sum(weight of
    the components that are measurable), and only when the evidence thresholds are met.
#}

{% macro growth_pct(earlier, recent, half='half') -%}
    CASE
        WHEN {{ half }} > 0 AND coalesce({{ earlier }}, 0) > 0
            THEN (CAST(coalesce({{ recent }}, 0) AS DOUBLE) - {{ earlier }}) * 100 / {{ earlier }}
    END
{%- endmacro %}

{% macro normalize_growth(expr, cap) -%}
    {#- DuckDB greatest()/least() skip NULLs, so guard explicitly: unmeasurable stays NULL. #}
    CASE WHEN ({{ expr }}) IS NOT NULL
        THEN (least(greatest({{ expr }}, -{{ cap }}), {{ cap }}) + {{ cap }}) / (2.0 * {{ cap }})
    END
{%- endmacro %}

{% macro weighted_score(weights, components, eligible) -%}
    CASE WHEN {{ eligible }} THEN round(
        100.0 * (
            {%- for name, weight in weights | dictsort %}
            coalesce({{ weight }} * ({{ components[name] }}), 0){% if not loop.last %} +{% endif %}
            {%- endfor %}
        ) / nullif(
            {%- for name, weight in weights | dictsort %}
            CASE WHEN ({{ components[name] }}) IS NOT NULL THEN {{ weight }} ELSE 0 END
            {%- if not loop.last %} +{% endif %}
            {%- endfor %}
        , 0),
        2
    ) END
{%- endmacro %}

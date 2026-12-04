
{% macro incremental_event_dates() %}

    {% if is_incremental() %}

        {% set affected_dates = var(
            'affected_dates',
            []
        ) %}

        {% if affected_dates | length == 0 %}

            {{ exceptions.raise_compiler_error(
                "Incremental execution requires "
                ~ "a non-empty affected_dates variable."
            ) }}

        {% endif %}

        WHERE event_date IN (

            {% for event_date in affected_dates %}

                {% if modules.re.fullmatch(
                    '[0-9]{4}-[0-9]{2}-[0-9]{2}',
                    event_date
                ) is none %}

                    {{ exceptions.raise_compiler_error(
                        "Invalid affected date: "
                        ~ event_date
                    ) }}

                {% endif %}

                toDate('{{ event_date }}')

                {% if not loop.last %},{% endif %}

            {% endfor %}

        )

    {% endif %}

{% endmacro %}

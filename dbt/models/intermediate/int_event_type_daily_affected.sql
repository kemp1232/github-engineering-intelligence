-- Event counts per UTC date and GitHub event type for the affected dates.

SELECT
    event_date,
    event_type,
    count(*) AS events,
    count(DISTINCT actor_id) AS actors,
    count(DISTINCT repo_id) AS repositories

FROM {{ ref('stg_github_events') }}

GROUP BY
    event_date,
    event_type

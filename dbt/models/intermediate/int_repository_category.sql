-- Technology category per repository active in the analysis window, from the explicit
-- rules in config/technology_rules.yml. org_login rules match the owner segment of the
-- repository name. First match by (priority, category) wins; otherwise 'other'.

WITH repos AS (

    SELECT
        d.repo_id,
        first(d.repository ORDER BY d.event_date DESC, d.last_observed_event DESC) AS repository
    FROM {{ ref('mart_repository_daily') }} AS d
    CROSS JOIN {{ ref('int_data_window') }} AS w
    WHERE d.event_date >= w.analysis_start
    GROUP BY d.repo_id

),

named AS (

    SELECT
        repo_id,
        repository,
        split_part(repository, '/', 1) AS owner
    FROM repos

),

matches AS (

    SELECT
        n.repo_id,
        first(r.category ORDER BY r.priority, r.category) AS category
    FROM named AS n
    INNER JOIN {{ source('inputs', 'technology_rules') }} AS r
        ON regexp_matches(
            CASE WHEN r.field = 'repo_name' THEN n.repository ELSE n.owner END,
            r.pattern,
            'i'
        )
    GROUP BY n.repo_id

)

SELECT
    n.repo_id,
    n.repository,
    n.owner,
    coalesce(m.category, 'other') AS category

FROM named AS n
LEFT JOIN matches AS m
    ON n.repo_id = m.repo_id

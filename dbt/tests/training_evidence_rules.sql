-- Training candidates: ranks are dense 1..n per candidate type among ok candidates,
-- normalized components stay in [0, 1], insufficient candidates explain why.
WITH ranked AS (

    SELECT
        candidate_type,
        count(*) FILTER (WHERE status = 'ok') AS ok_count,
        count(DISTINCT rank) FILTER (WHERE status = 'ok') AS distinct_ranks,
        max(rank) AS max_rank
    FROM {{ ref('dash_training') }}
    GROUP BY candidate_type

)

SELECT candidate_type, 'rank_sequence' AS problem
FROM ranked
WHERE ok_count != distinct_ranks OR coalesce(max_rank, 0) != ok_count

UNION ALL

SELECT candidate_type, 'component_range'
FROM {{ ref('dash_training') }}
WHERE component_contributor_growth NOT BETWEEN 0 AND 1
    OR component_contribution_growth NOT BETWEEN 0 AND 1
    OR component_star_trend NOT BETWEEN 0 AND 1
    OR component_fork_trend NOT BETWEEN 0 AND 1
    OR component_pr_activity_growth NOT BETWEEN 0 AND 1
    OR component_activity_consistency NOT BETWEEN 0 AND 1
    OR component_sustained_momentum NOT BETWEEN 0 AND 1

UNION ALL

SELECT candidate_type, 'missing_reasons'
FROM {{ ref('dash_training') }}
WHERE status = 'insufficient_evidence' AND len(reasons) = 0

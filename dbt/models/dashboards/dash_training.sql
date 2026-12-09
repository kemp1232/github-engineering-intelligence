-- Training intelligence (contract addendum Q2): repositories AND technology categories
-- ranked as candidates to investigate for upskilling by momentum evidence, computed only
-- over the complete weeks of the training window. Earlier/recent halves: the first and last
-- floor(n/2) complete weeks. Status insufficient_evidence (score and rank NULL) unless the
-- minimum complete weeks, distinct qualifying contributors and qualifying contributions are
-- met. Business relevance is not measured and must be assessed separately.

{% set t = var('training') %}
{% set cap = t['growth_cap_pct'] %}
{% set components = {
    'contributor_growth': normalize_growth('contributor_growth_pct', cap),
    'contribution_growth': normalize_growth('contribution_growth_pct', cap),
    'star_trend': normalize_growth('star_trend_pct', cap),
    'fork_trend': normalize_growth('fork_trend_pct', cap),
    'pr_activity_growth': normalize_growth('pr_activity_growth_pct', cap),
    'activity_consistency': 'activity_consistency',
    'sustained_momentum': 'sustained_momentum'
} %}

WITH weeks AS (

    SELECT week_start, is_complete
    FROM {{ ref('int_analysis_weeks') }}
    WHERE weeks_back < {{ t['window_weeks'] }}

),

complete AS (

    SELECT week_start, row_number() OVER (ORDER BY week_start) AS idx
    FROM weeks
    WHERE is_complete

),

n AS (

    SELECT count(*) AS complete_weeks, count(*) // 2 AS half FROM complete

),

repo_candidates AS (

    SELECT repo_id
    FROM {{ ref('int_repo_weekly') }}
    WHERE week_start IN (SELECT week_start FROM weeks)
    GROUP BY repo_id
    HAVING sum(qualifying_contribution_events) > 0
    ORDER BY sum(qualifying_contribution_events) DESC, repo_id
    LIMIT {{ t['top_n'] }}

),

candidates AS (

    SELECT
        'repository' AS candidate_type,
        CAST(k.repo_id AS VARCHAR) AS candidate_id,
        k.repo_id,
        coalesce(c.repository, CAST(k.repo_id AS VARCHAR)) AS label,
        coalesce(c.category, 'other') AS category
    FROM repo_candidates AS k
    LEFT JOIN {{ ref('int_repository_category') }} AS c
        ON k.repo_id = c.repo_id

    UNION ALL

    SELECT DISTINCT
        'technology' AS candidate_type,
        category AS candidate_id,
        CAST(NULL AS BIGINT) AS repo_id,
        category AS label,
        category
    FROM {{ ref('int_repository_category') }}

),

repo_series AS (

    SELECT
        'repository' AS candidate_type,
        CAST(r.repo_id AS VARCHAR) AS candidate_id,
        r.week_start,
        r.qualifying_contributors,
        r.qualifying_contribution_events,
        r.star_events,
        r.fork_events,
        r.prs_opened
    FROM {{ ref('int_repo_weekly') }} AS r
    WHERE r.repo_id IN (SELECT repo_id FROM repo_candidates)
        AND r.week_start IN (SELECT week_start FROM complete)

),

category_activity AS (

    SELECT
        c.category,
        r.week_start,
        CAST(sum(r.qualifying_contribution_events) AS BIGINT) AS qualifying_contribution_events,
        CAST(sum(r.star_events) AS BIGINT) AS star_events,
        CAST(sum(r.fork_events) AS BIGINT) AS fork_events,
        CAST(sum(r.prs_opened) AS BIGINT) AS prs_opened
    FROM {{ ref('int_repo_weekly') }} AS r
    INNER JOIN {{ ref('int_repository_category') }} AS c
        ON r.repo_id = c.repo_id
    WHERE r.week_start IN (SELECT week_start FROM complete)
    GROUP BY c.category, r.week_start

),

category_contributors AS (

    SELECT
        c.category,
        w.week_start,
        count(DISTINCT w.actor_id) AS qualifying_contributors
    FROM {{ ref('mart_contributor_weekly') }} AS w
    INNER JOIN {{ ref('int_repository_category') }} AS c
        ON w.repo_id = c.repo_id
    WHERE w.week_start IN (SELECT week_start FROM complete)
    GROUP BY c.category, w.week_start

),

series AS (

    SELECT * FROM repo_series

    UNION ALL

    SELECT
        'technology' AS candidate_type,
        a.category AS candidate_id,
        a.week_start,
        coalesce(k.qualifying_contributors, 0) AS qualifying_contributors,
        a.qualifying_contribution_events,
        a.star_events,
        a.fork_events,
        a.prs_opened
    FROM category_activity AS a
    LEFT JOIN category_contributors AS k
        ON a.category = k.category
        AND a.week_start = k.week_start

),

grid AS (

    SELECT
        k.candidate_type,
        k.candidate_id,
        c.week_start,
        c.idx,
        coalesce(s.qualifying_contributors, 0) AS qc,
        coalesce(s.qualifying_contribution_events, 0) AS qce,
        coalesce(s.star_events, 0) AS stars,
        coalesce(s.fork_events, 0) AS forks,
        coalesce(s.prs_opened, 0) AS prs
    FROM candidates AS k
    CROSS JOIN complete AS c
    LEFT JOIN series AS s
        ON k.candidate_type = s.candidate_type
        AND k.candidate_id = s.candidate_id
        AND c.week_start = s.week_start

),

with_previous AS (

    SELECT
        *,
        lag(qce) OVER (PARTITION BY candidate_type, candidate_id ORDER BY week_start) AS prev_qce,
        lag(week_start) OVER (PARTITION BY candidate_type, candidate_id ORDER BY week_start)
            AS prev_week
    FROM grid

),

agg AS (

    SELECT
        g.candidate_type,
        g.candidate_id,
        sum(g.qc) FILTER (WHERE g.idx <= n.half) AS earlier_qc,
        sum(g.qc) FILTER (WHERE g.idx > n.complete_weeks - n.half) AS recent_qc,
        sum(g.qce) FILTER (WHERE g.idx <= n.half) AS earlier_qce,
        sum(g.qce) FILTER (WHERE g.idx > n.complete_weeks - n.half) AS recent_qce,
        sum(g.stars) FILTER (WHERE g.idx <= n.half) AS earlier_stars,
        sum(g.stars) FILTER (WHERE g.idx > n.complete_weeks - n.half) AS recent_stars,
        sum(g.forks) FILTER (WHERE g.idx <= n.half) AS earlier_forks,
        sum(g.forks) FILTER (WHERE g.idx > n.complete_weeks - n.half) AS recent_forks,
        sum(g.prs) FILTER (WHERE g.idx <= n.half) AS earlier_prs,
        sum(g.prs) FILTER (WHERE g.idx > n.complete_weeks - n.half) AS recent_prs,
        count(*) FILTER (WHERE g.qce > 0) AS active_weeks,
        list(g.week_start ORDER BY g.week_start) FILTER (WHERE g.qce > 0)
            AS supporting_weeks,
        count(*) FILTER (WHERE g.prev_week = CAST(g.week_start - 7 AS DATE)) AS transitions,
        count(*) FILTER (
            WHERE g.prev_week = CAST(g.week_start - 7 AS DATE)
                AND g.qce > 0
                AND g.qce >= g.prev_qce
        ) AS sustained_transitions,
        CAST(sum(g.qce) AS BIGINT) AS total_qce,
        CAST(sum(g.stars) AS BIGINT) AS total_stars,
        CAST(sum(g.forks) AS BIGINT) AS total_forks,
        CAST(sum(g.prs) AS BIGINT) AS total_prs
    FROM with_previous AS g
    CROSS JOIN n
    GROUP BY g.candidate_type, g.candidate_id, n.half, n.complete_weeks

),

contributors AS (

    SELECT
        'repository' AS candidate_type,
        CAST(w.repo_id AS VARCHAR) AS candidate_id,
        count(DISTINCT w.actor_id) AS contributors
    FROM {{ ref('mart_contributor_weekly') }} AS w
    WHERE w.week_start IN (SELECT week_start FROM complete)
        AND w.repo_id IN (SELECT repo_id FROM repo_candidates)
    GROUP BY w.repo_id

    UNION ALL

    SELECT
        'technology' AS candidate_type,
        c.category AS candidate_id,
        count(DISTINCT w.actor_id) AS contributors
    FROM {{ ref('mart_contributor_weekly') }} AS w
    INNER JOIN {{ ref('int_repository_category') }} AS c
        ON w.repo_id = c.repo_id
    WHERE w.week_start IN (SELECT week_start FROM complete)
    GROUP BY c.category

),

metrics AS (

    SELECT
        k.candidate_type,
        k.candidate_id,
        k.repo_id,
        k.label,
        k.category,
        n.complete_weeks,
        n.half,
        coalesce(ct.contributors, 0) AS qualifying_contributors,
        coalesce(a.total_qce, 0) AS qualifying_contribution_events,
        coalesce(a.total_stars, 0) AS stars,
        coalesce(a.total_forks, 0) AS forks,
        coalesce(a.total_prs, 0) AS prs_opened,
        coalesce(a.supporting_weeks, CAST([] AS DATE[])) AS supporting_weeks,
        CASE WHEN n.half > 0 THEN CAST(coalesce(a.earlier_qc, 0) AS DOUBLE) / n.half END
            AS contributors_earlier_avg,
        CASE WHEN n.half > 0 THEN CAST(coalesce(a.recent_qc, 0) AS DOUBLE) / n.half END
            AS contributors_recent_avg,
        CASE WHEN n.half > 0 THEN CAST(coalesce(a.earlier_qce, 0) AS DOUBLE) / n.half END
            AS contributions_earlier_avg,
        CASE WHEN n.half > 0 THEN CAST(coalesce(a.recent_qce, 0) AS DOUBLE) / n.half END
            AS contributions_recent_avg,
        {{ growth_pct('a.earlier_qc', 'a.recent_qc', 'n.half') }} AS contributor_growth_pct,
        {{ growth_pct('a.earlier_qce', 'a.recent_qce', 'n.half') }} AS contribution_growth_pct,
        {{ growth_pct('a.earlier_stars', 'a.recent_stars', 'n.half') }} AS star_trend_pct,
        {{ growth_pct('a.earlier_forks', 'a.recent_forks', 'n.half') }} AS fork_trend_pct,
        {{ growth_pct('a.earlier_prs', 'a.recent_prs', 'n.half') }} AS pr_activity_growth_pct,
        CASE WHEN n.complete_weeks > 0
            THEN CAST(coalesce(a.active_weeks, 0) AS DOUBLE) / n.complete_weeks
        END AS activity_consistency,
        CASE WHEN a.transitions > 0
            THEN CAST(a.sustained_transitions AS DOUBLE) / a.transitions
        END AS sustained_momentum
    FROM candidates AS k
    CROSS JOIN n
    LEFT JOIN agg AS a
        ON k.candidate_type = a.candidate_type
        AND k.candidate_id = a.candidate_id
    LEFT JOIN contributors AS ct
        ON k.candidate_type = ct.candidate_type
        AND k.candidate_id = ct.candidate_id

),

judged AS (

    SELECT
        *,
        complete_weeks >= {{ t['min_complete_weeks'] }} AS meets_complete_weeks,
        qualifying_contributors >= {{ t['min_qualifying_contributors'] }} AS meets_contributors,
        qualifying_contribution_events >= {{ t['min_qualifying_contribution_events'] }}
            AS meets_contributions
    FROM metrics

),

scored AS (

    SELECT
        *,
        (meets_complete_weeks AND meets_contributors AND meets_contributions) AS eligible,
        {% for name, expr in components | dictsort %}
        {{ expr }} AS component_{{ name }},
        {% endfor %}
        {{ weighted_score(
            t['weights'],
            components,
            '(meets_complete_weeks AND meets_contributors AND meets_contributions)'
        ) }} AS score
    FROM judged

)

SELECT
    candidate_type,
    candidate_id,
    repo_id,
    label,
    category,
    CASE WHEN eligible THEN 'ok' ELSE 'insufficient_evidence' END AS status,
    score,
    CASE WHEN eligible THEN
        row_number() OVER (
            PARTITION BY candidate_type, eligible
            ORDER BY score DESC, label, candidate_id
        )
    END AS rank,
    complete_weeks,
    qualifying_contributors,
    qualifying_contribution_events,
    stars,
    forks,
    prs_opened,
    supporting_weeks,
    contributors_earlier_avg,
    contributors_recent_avg,
    contributions_earlier_avg,
    contributions_recent_avg,
    contributor_growth_pct,
    contribution_growth_pct,
    star_trend_pct,
    fork_trend_pct,
    pr_activity_growth_pct,
    activity_consistency,
    sustained_momentum,
    {% for name in components | sort %}
    component_{{ name }},
    {% endfor %}
    meets_complete_weeks,
    meets_contributors,
    meets_contributions,
    [
        r FOR r IN [
            CASE WHEN NOT meets_complete_weeks THEN
                'complete_weeks ' || complete_weeks || ' < ' || {{ t['min_complete_weeks'] }}
            END,
            CASE WHEN NOT meets_contributors THEN
                'qualifying_contributors ' || qualifying_contributors
                || ' < ' || {{ t['min_qualifying_contributors'] }}
            END,
            CASE WHEN NOT meets_contributions THEN
                'qualifying_contribution_events ' || qualifying_contribution_events
                || ' < ' || {{ t['min_qualifying_contribution_events'] }}
            END,
            CASE WHEN eligible AND contributor_growth_pct IS NULL THEN
                'contributor_growth not measurable: no contributors in earlier weeks'
            END,
            CASE WHEN eligible AND contribution_growth_pct IS NULL THEN
                'contribution_growth not measurable: no contributions in earlier weeks'
            END,
            CASE WHEN eligible AND star_trend_pct IS NULL THEN
                'star_trend not measurable: no stars in earlier weeks'
            END,
            CASE WHEN eligible AND fork_trend_pct IS NULL THEN
                'fork_trend not measurable: no forks in earlier weeks'
            END,
            CASE WHEN eligible AND pr_activity_growth_pct IS NULL THEN
                'pr_activity_growth not measurable: no opened PRs in earlier weeks'
            END,
            CASE WHEN eligible AND sustained_momentum IS NULL THEN
                'sustained_momentum not measurable: no consecutive complete weeks'
            END
        ]
        IF r IS NOT NULL
    ] AS reasons

FROM scored

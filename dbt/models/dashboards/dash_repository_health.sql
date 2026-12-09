-- Repository health: descriptive indicators over the complete weeks of the health window
-- (config/analytics.yml repository_health). Candidates are the top_n repositories by events
-- in the window. Score is NULL and status insufficient_evidence unless the minimum complete
-- weeks, events and opened PRs are met.

{% set h = var('health') %}
{% set caps = h['caps'] %}
{% set components = {
    'merge_ratio': 'merge_ratio',
    'review_intensity': 'CASE WHEN review_intensity IS NOT NULL THEN least(review_intensity / ' ~ caps['review_intensity'] ~ ', 1.0) END',
    'issue_closure_ratio': 'issue_closure_ratio',
    'contributor_breadth': 'CASE WHEN contributor_breadth IS NOT NULL THEN least(contributor_breadth / ' ~ caps['contributor_breadth'] ~ ', 1.0) END',
    'human_share': 'human_share'
} %}

WITH weeks AS (

    SELECT week_start, is_complete
    FROM {{ ref('int_analysis_weeks') }}
    WHERE weeks_back < {{ h['window_weeks'] }}

),

complete AS (

    SELECT week_start, row_number() OVER (ORDER BY week_start) AS idx
    FROM weeks
    WHERE is_complete

),

n AS (

    SELECT count(*) AS complete_weeks, count(*) // 2 AS half FROM complete

),

candidates AS (

    SELECT repo_id, CAST(sum(total_events) AS BIGINT) AS window_events
    FROM {{ ref('int_repo_weekly') }}
    WHERE week_start IN (SELECT week_start FROM weeks)
    GROUP BY repo_id
    ORDER BY window_events DESC, repo_id
    LIMIT {{ h['top_n'] }}

),

eligible AS (

    SELECT r.*, c.idx
    FROM {{ ref('int_repo_weekly') }} AS r
    INNER JOIN complete AS c
        ON r.week_start = c.week_start
    WHERE r.repo_id IN (SELECT repo_id FROM candidates)

),

activity AS (

    SELECT
        e.repo_id,
        CAST(sum(e.total_events) AS BIGINT) AS events,
        CAST(sum(e.other_events) AS BIGINT) AS other_events,
        CAST(sum(e.prs_opened) AS BIGINT) AS prs_opened,
        CAST(sum(e.prs_merged) AS BIGINT) AS prs_merged,
        CAST(sum(e.review_events) AS BIGINT) AS review_events,
        CAST(sum(e.issues_opened) AS BIGINT) AS issues_opened,
        CAST(sum(e.issue_closure_events) AS BIGINT) AS issue_closure_events,
        count(*) FILTER (WHERE e.total_events > 0) AS active_weeks,
        CAST(coalesce(sum(e.total_events) FILTER (WHERE e.idx <= n.half), 0) AS BIGINT)
            AS earlier_events,
        CAST(
            coalesce(sum(e.total_events) FILTER (WHERE e.idx > n.complete_weeks - n.half), 0)
            AS BIGINT
        ) AS recent_events
    FROM eligible AS e
    CROSS JOIN n
    GROUP BY e.repo_id, n.half, n.complete_weeks

),

actor_totals AS (

    SELECT
        w.repo_id,
        w.actor_id,
        sum(w.qualifying_contribution_events) AS q
    FROM {{ ref('mart_contributor_weekly') }} AS w
    WHERE w.week_start IN (SELECT week_start FROM complete)
        AND w.repo_id IN (SELECT repo_id FROM candidates)
    GROUP BY w.repo_id, w.actor_id

),

breadth AS (

    SELECT repo_id, count(*) AS contributors, max(q) AS top_q, sum(q) AS total_q
    FROM actor_totals
    GROUP BY repo_id

),

base AS (

    SELECT
        k.repo_id,
        coalesce(cat.repository, CAST(k.repo_id AS VARCHAR)) AS repository,
        coalesce(cat.category, 'other') AS category,
        k.window_events,
        n.complete_weeks,
        n.half,
        coalesce(a.events, 0) AS events,
        coalesce(a.prs_opened, 0) AS prs_opened,
        coalesce(a.issues_opened, 0) AS issues_opened,
        CASE WHEN a.prs_opened > 0
            THEN least(CAST(a.prs_merged AS DOUBLE) / a.prs_opened, 1.0) END AS merge_ratio,
        CASE WHEN a.prs_opened > 0
            THEN CAST(a.review_events AS DOUBLE) / a.prs_opened END AS review_intensity,
        CASE WHEN a.issues_opened > 0
            THEN least(CAST(a.issue_closure_events AS DOUBLE) / a.issues_opened, 1.0)
        END AS issue_closure_ratio,
        CASE WHEN n.complete_weeks > 0
            THEN CAST(coalesce(b.contributors, 0) AS DOUBLE) END AS contributor_breadth,
        CASE WHEN a.events > 0
            THEN CAST(a.other_events AS DOUBLE) / a.events END AS human_share,
        CASE WHEN b.total_q > 0
            THEN CAST(b.top_q AS DOUBLE) / b.total_q END AS top_contributor_share,
        {{ growth_pct('a.earlier_events', 'a.recent_events', 'n.half') }} AS activity_growth_pct,
        CASE WHEN n.complete_weeks > 0
            THEN CAST(coalesce(a.active_weeks, 0) AS DOUBLE) / n.complete_weeks
        END AS active_week_ratio
    FROM candidates AS k
    CROSS JOIN n
    LEFT JOIN activity AS a
        ON k.repo_id = a.repo_id
    LEFT JOIN breadth AS b
        ON k.repo_id = b.repo_id
    LEFT JOIN {{ ref('int_repository_category') }} AS cat
        ON k.repo_id = cat.repo_id

),

judged AS (

    SELECT
        *,
        (
            complete_weeks >= {{ h['min_complete_weeks'] }}
            AND events >= {{ h['min_events'] }}
            AND prs_opened >= {{ h['min_prs_opened'] }}
        ) AS meets_thresholds
    FROM base

)

SELECT
    repo_id,
    repository,
    category,
    window_events,
    CASE WHEN meets_thresholds THEN 'ok' ELSE 'insufficient_evidence' END AS status,
    {{ weighted_score(h['weights'], components, 'meets_thresholds') }} AS score,
    merge_ratio,
    review_intensity,
    issue_closure_ratio,
    contributor_breadth,
    human_share,
    top_contributor_share,
    activity_growth_pct,
    active_week_ratio,
    complete_weeks,
    events,
    prs_opened,
    issues_opened,
    [
        r FOR r IN [
            CASE WHEN complete_weeks < {{ h['min_complete_weeks'] }} THEN
                'complete_weeks ' || complete_weeks || ' < ' || {{ h['min_complete_weeks'] }}
            END,
            CASE WHEN events < {{ h['min_events'] }} THEN
                'events ' || events || ' < ' || {{ h['min_events'] }}
            END,
            CASE WHEN prs_opened < {{ h['min_prs_opened'] }} THEN
                'prs_opened ' || prs_opened || ' < ' || {{ h['min_prs_opened'] }}
            END,
            CASE WHEN meets_thresholds AND issue_closure_ratio IS NULL THEN
                'issue_closure_ratio not measurable: no issues opened in complete weeks'
            END,
            CASE WHEN meets_thresholds AND activity_growth_pct IS NULL THEN
                'activity_growth_pct not measurable: needs 2+ complete weeks with earlier activity'
            END
        ]
        IF r IS NOT NULL
    ] AS reasons

FROM judged

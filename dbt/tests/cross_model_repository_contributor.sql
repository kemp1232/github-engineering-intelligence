WITH combined AS (

    SELECT
        event_date,
        repo_id,
        CAST(total_events AS BIGINT) AS events_diff,
        CAST(bot_events AS BIGINT) AS bot_diff,
        CAST(other_events AS BIGINT) AS other_diff,
        CAST(active_actors AS BIGINT) AS actors_diff,
        CAST(active_bot_actors AS BIGINT) AS bot_actors_diff,
        CAST(active_other_actors AS BIGINT) AS other_actors_diff,
        CAST(star_events AS BIGINT) AS stars_diff,
        CAST(fork_events AS BIGINT) AS forks_diff,
        CAST(push_events AS BIGINT) AS pushes_diff,
        CAST(prs_opened AS BIGINT) AS pr_opened_diff,
        CAST(prs_merged AS BIGINT) AS pr_merged_diff,
        CAST(issues_opened AS BIGINT) AS issue_opened_diff,
        CAST(issue_closure_events AS BIGINT) AS issue_closed_diff,
        CAST(1 AS BIGINT) AS grain_diff
    FROM {{ ref('mart_repository_daily') }}

    UNION ALL

    SELECT
        event_date,
        repo_id,
        -CAST(sum(total_events) AS BIGINT),
        -CAST(sum(bot_events) AS BIGINT),
        -CAST(sum(other_events) AS BIGINT),
        -CAST(count(DISTINCT actor_id) AS BIGINT),
        -CAST(count(DISTINCT actor_id) FILTER (WHERE bot_events > 0) AS BIGINT),
        -CAST(count(DISTINCT actor_id) FILTER (WHERE other_events > 0) AS BIGINT),
        -CAST(sum(star_events) AS BIGINT),
        -CAST(sum(fork_events) AS BIGINT),
        -CAST(sum(push_events) AS BIGINT),
        -CAST(sum(prs_opened) AS BIGINT),
        -CAST(sum(prs_merged) AS BIGINT),
        -CAST(sum(issues_opened) AS BIGINT),
        -CAST(sum(issue_closure_events) AS BIGINT),
        CAST(-1 AS BIGINT)
    FROM {{ ref('mart_contributor_daily') }}
    GROUP BY event_date, repo_id

)

SELECT
    event_date,
    repo_id
FROM combined
GROUP BY event_date, repo_id
HAVING
    sum(events_diff) != 0
    OR sum(bot_diff) != 0
    OR sum(other_diff) != 0
    OR sum(actors_diff) != 0
    OR sum(bot_actors_diff) != 0
    OR sum(other_actors_diff) != 0
    OR sum(stars_diff) != 0
    OR sum(forks_diff) != 0
    OR sum(pushes_diff) != 0
    OR sum(pr_opened_diff) != 0
    OR sum(pr_merged_diff) != 0
    OR sum(issue_opened_diff) != 0
    OR sum(issue_closed_diff) != 0
    OR sum(grain_diff) != 0

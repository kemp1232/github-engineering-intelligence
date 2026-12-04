
WITH combined AS (

    SELECT
        event_date,
        repo_id,

        toInt64(total_events) AS events_diff,
        toInt64(bot_events) AS bot_diff,
        toInt64(other_events) AS other_diff,

        toInt64(active_actors) AS actors_diff,
        toInt64(active_bot_actors) AS bot_actors_diff,
        toInt64(active_other_actors) AS other_actors_diff,

        toInt64(star_events) AS stars_diff,
        toInt64(fork_events) AS forks_diff,
        toInt64(push_events) AS pushes_diff,

        toInt64(prs_opened) AS pr_opened_diff,
        toInt64(prs_merged) AS pr_merged_diff,

        toInt64(issues_opened) AS issue_opened_diff,
        toInt64(issue_closure_events) AS issue_closed_diff,

        toInt64(1) AS grain_diff

    FROM {{ ref('mart_repository_daily') }}

    UNION ALL

    SELECT
        event_date,
        repo_id,

        -toInt64(sum(total_events)),
        -toInt64(sum(bot_events)),
        -toInt64(sum(other_events)),

        -toInt64(uniqExact(actor_id)),

        -toInt64(
            uniqExactIf(actor_id, bot_events > 0)
        ),

        -toInt64(
            uniqExactIf(actor_id, other_events > 0)
        ),

        -toInt64(sum(star_events)),
        -toInt64(sum(fork_events)),
        -toInt64(sum(push_events)),

        -toInt64(sum(prs_opened)),
        -toInt64(sum(prs_merged)),

        -toInt64(sum(issues_opened)),
        -toInt64(sum(issue_closure_events)),

        toInt64(-1)

    FROM {{ ref('mart_contributor_daily') }}

    GROUP BY
        event_date,
        repo_id

)

SELECT
    event_date,
    repo_id

FROM combined

GROUP BY
    event_date,
    repo_id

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

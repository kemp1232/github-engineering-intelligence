
import math
import statistics
import time

from github_engineering_intelligence.loading.clickhouse_client import (
    create_client,
)


SILVER = "github_analytics.github_events"

GOLD = (
    "github_analytics.benchmark_repository_daily"
)

WARMUP_RUNS = 3
BENCHMARK_RUNS = 20

REPO_ID = 1103012935  # openclaw/openclaw

SETTINGS = {
    "use_query_cache": 0,
    "max_threads": 2,
}


SCENARIOS = {
    "global_overview": {
        "silver": f"""
            SELECT
                count(),
                countIf(
                    event_type = 'WatchEvent'
                    AND action = 'started'
                ),
                countIf(
                    event_type = 'PullRequestEvent'
                    AND action = 'opened'
                ),
                countIf(
                    event_type = 'PullRequestEvent'
                    AND action = 'merged'
                ),
                countIf(
                    event_type = 'IssuesEvent'
                    AND action = 'opened'
                ),
                countIf(
                    event_type = 'IssuesEvent'
                    AND action = 'closed'
                )
            FROM {SILVER}
        """,
        "gold": f"""
            SELECT
                sum(total_events),
                sum(star_events),
                sum(prs_opened),
                sum(prs_merged),
                sum(issues_opened),
                sum(issue_closure_events)
            FROM {GOLD}
        """,
    },

    "repository_activity_ranking": {
        "silver": f"""
            SELECT
                repo_id,
                count() AS activity
            FROM {SILVER}
            GROUP BY repo_id
            ORDER BY activity DESC, repo_id
            LIMIT 20
        """,
        "gold": f"""
            SELECT
                repo_id,
                sum(total_events) AS activity
            FROM {GOLD}
            GROUP BY repo_id
            ORDER BY activity DESC, repo_id
            LIMIT 20
        """,
    },

    "star_acquisition_ranking": {
        "silver": f"""
            SELECT
                repo_id,
                count() AS stars
            FROM {SILVER}
            WHERE event_type = 'WatchEvent'
                AND action = 'started'
            GROUP BY repo_id
            ORDER BY stars DESC, repo_id
            LIMIT 20
        """,
        "gold": f"""
            SELECT
                repo_id,
                sum(star_events) AS stars
            FROM {GOLD}
            WHERE star_events > 0
            GROUP BY repo_id
            ORDER BY stars DESC, repo_id
            LIMIT 20
        """,
    },

    "repository_daily_activity": {
        "silver": f"""
            SELECT
                event_date,
                count() AS activity,
                countIf(
                    event_type = 'WatchEvent'
                    AND action = 'started'
                ),
                countIf(
                    event_type = 'PullRequestEvent'
                    AND action = 'opened'
                ),
                countIf(
                    event_type = 'PullRequestEvent'
                    AND action = 'merged'
                )
            FROM {SILVER}
            WHERE repo_id = {REPO_ID}
            GROUP BY event_date
            ORDER BY event_date
        """,
        "gold": f"""
            SELECT
                event_date,
                sum(total_events) AS activity,
                sum(star_events),
                sum(prs_opened),
                sum(prs_merged)
            FROM {GOLD}
            WHERE repo_id = {REPO_ID}
            GROUP BY event_date
            ORDER BY event_date
        """,
    },

    "daily_platform_activity": {
        "silver": f"""
            SELECT
                event_date,
                count(),
                countIf(
                    endsWith(
                        lower(ifNull(actor_login, '')),
                        '[bot]'
                    )
                )
            FROM {SILVER}
            GROUP BY event_date
            ORDER BY event_date
        """,
        "gold": f"""
            SELECT
                event_date,
                sum(total_events),
                sum(bot_events)
            FROM {GOLD}
            GROUP BY event_date
            ORDER BY event_date
        """,
    },
}


def execute_query(client, sql):
    started = time.perf_counter()

    result = client.query(
        sql,
        settings=SETTINGS,
    )

    elapsed_ms = (
        time.perf_counter() - started
    ) * 1000

    summary = result.summary or {}

    server_elapsed_ns = summary.get(
        "elapsed_ns"
    )

    return {
        "result": result.result_rows,
        "client_ms": elapsed_ms,

        "server_ms": (
            int(server_elapsed_ns) / 1_000_000
            if server_elapsed_ns is not None
            else None
        ),

        "read_rows": (
            int(summary["read_rows"])
            if "read_rows" in summary
            else None
        ),

        "read_bytes": (
            int(summary["read_bytes"])
            if "read_bytes" in summary
            else None
        ),
    }


def percentile(values, fraction):
    ordered = sorted(values)

    index = max(
        0,
        math.ceil(len(ordered) * fraction) - 1,
    )

    return ordered[index]


def median_optional(results, key):
    values = [
        row[key]
        for row in results
        if row[key] is not None
    ]

    if not values:
        return None

    return statistics.median(values)


def summarize(results):
    client_times = [
        row["client_ms"]
        for row in results
    ]

    return {
        "client_median_ms": statistics.median(
            client_times
        ),

        "client_p95_ms": percentile(
            client_times,
            0.95,
        ),

        "server_median_ms": median_optional(
            results,
            "server_ms",
        ),

        "read_rows": median_optional(
            results,
            "read_rows",
        ),

        "read_bytes": median_optional(
            results,
            "read_bytes",
        ),
    }


def format_metric(value):
    if value is None:
        return "Unavailable"

    return f"{value:,.2f}"


def benchmark_scenario(client, name, queries):
    print(f"\n{name}")
    print("-" * 60)

    silver = execute_query(
        client,
        queries["silver"],
    )

    gold = execute_query(
        client,
        queries["gold"],
    )

    expected = silver["result"]

    assert expected == gold["result"], (
        f"Result mismatch: {name}"
    )

    print("Result consistency: PASSED")

    for _ in range(WARMUP_RUNS):
        execute_query(client, queries["silver"])
        execute_query(client, queries["gold"])

    measurements = {
        "silver": [],
        "gold": [],
    }

    for iteration in range(BENCHMARK_RUNS):
        # Alternate execution order to reduce
        # systematic cache/order bias.
        order = (
            ("silver", "gold")
            if iteration % 2 == 0
            else ("gold", "silver")
        )

        for layer in order:
            result = execute_query(
                client,
                queries[layer],
            )

            assert result["result"] == expected

            measurements[layer].append(
                result
            )

    silver_stats = summarize(
        measurements["silver"]
    )

    gold_stats = summarize(
        measurements["gold"]
    )

    labels = {
        "client_median_ms": "Client median (ms)",
        "client_p95_ms": "Client P95 (ms)",
        "server_median_ms": "Server median (ms)",
        "read_rows": "Rows read",
        "read_bytes": "Bytes read",
    }

    print(
        f"{'Metric':<25}"
        f"{'Silver':>15}"
        f"{'Gold':>15}"
    )

    for key, label in labels.items():
        print(
            f"{label:<25}"
            f"{format_metric(silver_stats[key]):>15}"
            f"{format_metric(gold_stats[key]):>15}"
        )

    silver_ms = silver_stats[
        "client_median_ms"
    ]

    gold_ms = gold_stats[
        "client_median_ms"
    ]

    if gold_ms > 0:
        speedup = silver_ms / gold_ms

        improvement = (
            1 - gold_ms / silver_ms
        ) * 100

        print(
            f"Client latency speedup: "
            f"{speedup:.2f}x"
        )

        print(
            f"Client latency reduction: "
            f"{improvement:.2f}%"
        )

    return silver_stats, gold_stats


def main():
    client = create_client()

    try:
        print("Analytical query benchmark")
        print("==========================")
        print(f"Warmup runs: {WARMUP_RUNS}")
        print(f"Measured runs: {BENCHMARK_RUNS}")
        print("Query cache: Disabled")
        print("Maximum threads: 2")

        for name, queries in SCENARIOS.items():
            benchmark_scenario(
                client,
                name,
                queries,
            )

        print("\nAll benchmark scenarios completed.")

    finally:
        client.close()


if __name__ == "__main__":
    main()

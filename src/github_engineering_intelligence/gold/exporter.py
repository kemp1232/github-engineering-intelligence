"""Export marts (Parquet) and dashboard datasets (canonical JSON) from the built DuckDB.

JSON shapes are the frozen contracts in docs/data-models.md ("Dashboard dataset
contracts"); the Worker serves them unchanged. Missing values are ``null`` whenever coverage
or evidence is insufficient; dates without data are absent, never zero.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from github_engineering_intelligence.gold.params import AnalyticsParams
from github_engineering_intelligence.gold.serialize import (
    ObjectPayload,
    json_payload,
    parquet_payload,
    rows,
)

DATASET_NAMES = (
    "overview",
    "contributors",
    "pull_requests_issues",
    "technology",
    "repository_health",
    "training",
    "pipeline",
)

MART_EXPORTS: dict[str, str] = {
    "mart_contributor_weekly": "week_start, repo_id, actor_id",
    "mart_contributor_retention": "week_start, repo_id",
    "mart_pr_lifecycle": "repo_id, pr_id",
    "mart_issue_lifecycle": "repo_id, issue_id",
    "mart_weekly_coverage": "week_start",
}

DURATION_BUCKETS: list[tuple[str, int, int | None]] = [
    ("< 1 hour", 0, 3600),
    ("1 hour - 1 day", 3600, 86400),
    ("1 - 7 days", 86400, 604800),
    ("7 - 30 days", 604800, 2592000),
    ("> 30 days", 2592000, None),
]

TOP_CONTRIBUTORS_PER_REPO = 20
TRENDING_REPOSITORIES = 20


class PayloadTooLargeError(RuntimeError):
    pass


def _d(label: str, description: str, unit: str) -> dict[str, str]:
    return {"label": label, "description": description, "unit": unit}


COMMON_NOTES = [
    "Metrics describe public events observed in GH Archive, not complete GitHub activity.",
    "Bots are detected with the '[bot]' login suffix heuristic; 'human' means not detected "
    "as a bot.",
]

DEFINITIONS: dict[str, dict[str, dict[str, str]]] = {
    "overview": {
        "total_events": _d("Events", "Observed public GitHub events.", "count"),
        "active_repositories": _d(
            "Active repositories", "Repositories with at least one event that day.", "count"
        ),
        "active_actors": _d("Active actors", "Distinct actors with any event that day.", "count"),
        "active_human_actors": _d(
            "Active human actors", "Distinct actors with an event not detected as bot.", "count"
        ),
        "bot_events": _d("Bot events", "Events by logins ending in [bot].", "count"),
        "prs_opened": _d("PRs opened", "PullRequestEvent with action 'opened'.", "count"),
        "prs_merged": _d("PRs merged", "PullRequestEvent with action 'merged'.", "count"),
        "issues_opened": _d("Issues opened", "IssuesEvent with action 'opened'.", "count"),
        "issues_closed": _d(
            "Issue closures", "IssuesEvent with action 'closed' (repeated closures count).", "count"
        ),
        "stars": _d("Stars", "Observed star acquisitions (WatchEvent started).", "count"),
        "forks": _d("Forks", "Observed ForkEvents.", "count"),
        "releases": _d("Releases", "Observed ReleaseEvents.", "count"),
    },
    "contributors": {
        "qualifying_contributors": _d(
            "Contributors",
            "Distinct non-bot actors with a contribution event (push, PR, review, issue, "
            "comment, release).",
            "count",
        ),
        "retention_pct": _d(
            "Retention",
            "Share of the previous week's contributors active again this week. Null unless "
            "both weeks have complete (168 h) verified coverage.",
            "percent",
        ),
        "growth_pct": _d(
            "Contributor growth",
            "Change in weekly contributors versus the previous week. Null unless both weeks "
            "are complete.",
            "percent",
        ),
    },
    "pull_requests_issues": {
        "prs_merged": _d("PRs merged", "PullRequestEvent with action 'merged'.", "count"),
        "pr_merge_duration": _d(
            "Time to merge",
            "Seconds from the earliest observed 'opened' to the earliest 'merged' event, "
            "only when both are observed.",
            "seconds",
        ),
        "issue_resolution_duration": _d(
            "Issue resolution time",
            "Seconds from issue creation to the latest observed closure (elapsed time, "
            "not work time).",
            "seconds",
        ),
        "pr_status": _d(
            "Observed PR status",
            "Status from observed lifecycle events; not authoritative current status.",
            "count",
        ),
    },
    "technology": {
        "events": _d("Events", "Events in repositories of the category.", "count"),
        "contributors": _d(
            "Contributors", "Distinct non-bot contributors in the category's repositories.", "count"
        ),
        "share_pct": _d("Share", "Share of all events in the window.", "percent"),
    },
    "repository_health": {
        "score": _d(
            "Health score",
            "100 x weighted mean of merge ratio, review intensity, issue closure ratio, "
            "contributor breadth and human share over complete weeks; null when evidence is "
            "insufficient.",
            "score",
        ),
        "merge_ratio": _d("Merge ratio", "PRs merged / PRs opened (capped at 1).", "ratio"),
        "review_intensity": _d(
            "Review intensity", "Review and review-comment events per opened PR.", "ratio"
        ),
        "issue_closure_ratio": _d(
            "Issue closure ratio", "Issue closures / issues opened (capped at 1).", "ratio"
        ),
        "contributor_breadth": _d(
            "Contributor breadth", "Distinct qualifying contributors in complete weeks.", "count"
        ),
        "top_contributor_share": _d(
            "Concentration",
            "Share of qualifying contributions made by the single most active contributor.",
            "ratio",
        ),
    },
    "training": {
        "score": _d(
            "Momentum score",
            "100 x weighted mean of normalized momentum components over complete weeks; null "
            "when evidence is insufficient.",
            "score",
        ),
        "contributor_growth_pct": _d(
            "Contributor growth",
            "Recent vs earlier half of the complete weeks, average weekly qualifying contributors.",
            "percent",
        ),
        "activity_consistency": _d(
            "Consistency", "Complete weeks with qualifying contributions / complete weeks.", "ratio"
        ),
        "sustained_momentum": _d(
            "Sustained momentum",
            "Share of consecutive complete-week transitions where qualifying contributions did "
            "not decline.",
            "ratio",
        ),
    },
    "pipeline": {
        "quarantined": _d(
            "Quarantined", "Rows rejected by Silver quality rules (first match).", "count"
        ),
        "duplicates": _d("Duplicates", "Rows dropped by event_id deduplication.", "count"),
    },
}


@dataclass(frozen=True)
class ExportContext:
    version_id: str
    generated_at: str
    work: Path
    threads: int
    params: AnalyticsParams
    rules_version: str
    coverage_rows: list[dict[str, Any]]
    pipeline: dict[str, Any] = field(default_factory=dict)

    @property
    def max_payload_bytes(self) -> int:
        return int(self.params.dashboard["max_payload_bytes"])


def coverage_summary(coverage_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    weeks = [
        {
            "week_start": row["week_start"],
            "expected_hours": row["expected_hours"],
            "ingested_hours": row["ingested_hours"],
            "transformed_hours": row["transformed_hours"],
            "verified_hours": row["verified_loaded_hours"],
            "verified_pct": row["verified_loaded_pct"],
            "status": row["verified_coverage_status"],
        }
        for row in sorted(coverage_rows, key=lambda r: r["week_start"])
    ]
    complete = [w["week_start"] for w in weeks if w["status"] == "complete"]
    return {
        "weeks": weeks,
        "complete_weeks": len(complete),
        "latest_complete_week": complete[-1] if complete else None,
    }


def data_range(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    row = con.execute("SELECT data_start, data_end FROM main.int_data_window").fetchone()
    start, end = row if row else (None, None)
    return {
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
    }


def _envelope(
    con: duckdb.DuckDBPyConnection,
    name: str,
    ctx: ExportContext,
    data: Any,
    notes: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "dataset": name,
        "snapshot_version": ctx.version_id,
        "generated_at": ctx.generated_at,
        "data_range": data_range(con),
        "coverage": coverage_summary(ctx.coverage_rows),
        "definitions": DEFINITIONS.get(name, {}),
        "notes": [*COMMON_NOTES, *notes],
        "data": data,
    }


def _bounded(payload: ObjectPayload, limit: int) -> ObjectPayload:
    if payload.size > limit:
        raise PayloadTooLargeError(
            f"{payload.dataset} payload is {payload.size} bytes, above the {limit} byte bound"
        )
    return payload


# ---------------------------------------------------------------------------- marts
def export_marts(
    con: duckdb.DuckDBPyConnection, work: Path, *, threads: int
) -> dict[str, ObjectPayload]:
    payloads = {}
    for model, order in MART_EXPORTS.items():
        payloads[model] = parquet_payload(
            con,
            model,
            f"SELECT * FROM main.{model} ORDER BY {order}",
            Path(work) / "out" / "marts" / f"{model}.parquet",
            threads=threads,
        )
    return payloads


# ---------------------------------------------------------------------------- dashboards
def _overview(con: duckdb.DuckDBPyConnection) -> tuple[dict, list[str]]:
    daily = rows(con, "SELECT * FROM main.dash_overview_daily ORDER BY date")
    event_types = rows(
        con,
        """
        SELECT e.event_type, CAST(sum(e.events) AS BIGINT) AS events
        FROM main.dash_event_type_daily AS e
        CROSS JOIN main.int_data_window AS w
        WHERE e.event_date BETWEEN w.window_start AND w.data_end
        GROUP BY e.event_type
        ORDER BY events DESC, e.event_type
        """,
    )
    notes = []
    observed = {row["event_type"] for row in event_types}
    absent = [t for t in ("PushEvent", "CreateEvent", "DeleteEvent") if t not in observed]
    if absent and event_types:
        notes.append(
            f"{', '.join(absent)} not present in the source archives for this window: related "
            "metrics mean 'not present in source', not 'no activity'."
        )
    return {"daily": daily, "event_types": event_types}, notes


def _contributors(con: duckdb.DuckDBPyConnection) -> dict:
    return {
        "daily": rows(con, "SELECT * FROM main.dash_contributors_daily ORDER BY date"),
        "weekly": rows(con, "SELECT * FROM main.dash_contributors_weekly ORDER BY week_start"),
        "top": rows(
            con,
            "SELECT * FROM main.dash_top_contributors "
            "ORDER BY qualifying_contribution_events DESC, actor_id",
        ),
    }


def _duration_summary(
    con: duckdb.DuckDBPyConnection, model: str, column: str, where: str = "TRUE"
) -> dict:
    statuses = {
        row["duration_status"]: int(row["n"])
        for row in rows(
            con,
            f"SELECT duration_status, count(*) AS n FROM main.{model} WHERE {where} GROUP BY 1",
        )
    }
    measurable = statuses.pop("measurable", 0)
    quantiles = con.execute(
        f"""
        SELECT quantile_disc({column}, 0.5), quantile_disc({column}, 0.9)
        FROM main.{model}
        WHERE {where} AND duration_status = 'measurable'
        """
    ).fetchone()
    buckets = []
    for label, low, high in DURATION_BUCKETS:
        upper = f"AND {column} < {high}" if high is not None else ""
        count = con.execute(
            f"SELECT count(*) FROM main.{model} WHERE {where} "
            f"AND duration_status = 'measurable' AND {column} >= {low} {upper}"
        ).fetchone()[0]
        buckets.append(
            {"label": label, "min_seconds": low, "max_seconds": high, "count": int(count)}
        )
    return {
        "measurable": measurable,
        "not_measurable": dict(sorted(statuses.items())),
        "p50_seconds": quantiles[0] if quantiles else None,
        "p90_seconds": quantiles[1] if quantiles else None,
        "buckets": buckets,
    }


def _status_counts(
    con: duckdb.DuckDBPyConnection, model: str, keys: Sequence[str], where: str = "TRUE"
) -> dict[str, int]:
    counts = dict.fromkeys(keys, 0)
    for row in rows(
        con, f"SELECT observed_status, count(*) AS n FROM main.{model} WHERE {where} GROUP BY 1"
    ):
        counts[row["observed_status"]] = int(row["n"])
    return counts


PR_STATUSES = ("merged", "closed", "open_observed", "unknown")
ISSUE_STATUSES = ("closed", "open_observed", "unknown")


def _pull_requests_issues(con: duckdb.DuckDBPyConnection) -> dict:
    return {
        "daily": rows(con, "SELECT * FROM main.dash_pr_issue_daily ORDER BY date"),
        "pr_status": _status_counts(con, "mart_pr_lifecycle", PR_STATUSES),
        "issue_status": _status_counts(con, "mart_issue_lifecycle", ISSUE_STATUSES),
        "pr_merge_duration": _duration_summary(con, "mart_pr_lifecycle", "merge_duration_seconds"),
        "issue_resolution_duration": _duration_summary(
            con, "mart_issue_lifecycle", "resolution_duration_seconds"
        ),
    }


TRAINING_EVIDENCE = (
    "contributors_earlier_avg",
    "contributors_recent_avg",
    "contributions_earlier_avg",
    "contributions_recent_avg",
    "contributor_growth_pct",
    "contribution_growth_pct",
    "star_trend_pct",
    "fork_trend_pct",
    "pr_activity_growth_pct",
    "activity_consistency",
    "sustained_momentum",
)


def _window_weeks(con: duckdb.DuckDBPyConnection, window_weeks: int) -> list[dict]:
    return rows(
        con,
        "SELECT week_start, coverage_status AS status, verified_loaded_pct AS verified_pct "
        f"FROM main.int_analysis_weeks WHERE weeks_back < {int(window_weeks)} ORDER BY week_start",
    )


def _training_candidates(
    con: duckdb.DuckDBPyConnection, params: AnalyticsParams
) -> tuple[list[dict], list[dict], list[dict]]:
    t = params.training
    weeks = _window_weeks(con, t["window_weeks"])
    window = {
        "window_weeks": t["window_weeks"],
        "complete_weeks": sum(1 for w in weeks if w["status"] == "complete"),
        "partial_weeks": sum(1 for w in weeks if w["status"] == "partial"),
        "missing_weeks": sum(1 for w in weeks if w["status"] == "missing"),
    }
    components = sorted(t["weights"])
    out: dict[str, list[dict]] = {"repository": [], "technology": []}
    for row in rows(
        con,
        """
        SELECT * FROM main.dash_training
        ORDER BY candidate_type, rank NULLS LAST, label, candidate_id
        """,
    ):
        out[row["candidate_type"]].append(
            {
                "candidate_type": row["candidate_type"],
                "candidate_id": row["candidate_id"],
                "repo_id": row["repo_id"],
                "label": row["label"],
                "category": row["category"],
                "status": row["status"],
                "score": row["score"],
                "rank": row["rank"],
                "evidence": {k: row[k] for k in TRAINING_EVIDENCE},
                "components": {k: row[f"component_{k}"] for k in components},
                "sample": {
                    "complete_weeks": row["complete_weeks"],
                    "qualifying_contributors": row["qualifying_contributors"],
                    "qualifying_contribution_events": row["qualifying_contribution_events"],
                    "stars": row["stars"],
                    "forks": row["forks"],
                    "prs_opened": row["prs_opened"],
                },
                "supporting_weeks": list(row["supporting_weeks"] or []),
                "coverage": dict(window),
                "eligibility": {
                    "meets_complete_weeks": bool(row["meets_complete_weeks"]),
                    "meets_contributors": bool(row["meets_contributors"]),
                    "meets_contributions": bool(row["meets_contributions"]),
                    "eligible": row["status"] == "ok",
                },
                "reasons": list(row["reasons"] or []),
            }
        )
    return out["repository"], out["technology"], weeks


def _training(con: duckdb.DuckDBPyConnection, params: AnalyticsParams) -> dict:
    t = params.training
    repositories, technologies, weeks = _training_candidates(con, params)
    return {
        "window_weeks": t["window_weeks"],
        "thresholds": {
            "min_complete_weeks": t["min_complete_weeks"],
            "min_qualifying_contributors": t["min_qualifying_contributors"],
            "min_qualifying_contribution_events": t["min_qualifying_contribution_events"],
            "growth_cap_pct": t["growth_cap_pct"],
        },
        "weights": dict(sorted(t["weights"].items())),
        "caveat": t["caveat"],
        "window": weeks,
        "evaluation_weeks": [w["week_start"] for w in weeks if w["status"] == "complete"],
        "repositories": repositories,
        "technologies": technologies,
    }


def _momentum_signal(candidate: Mapping[str, Any]) -> dict:
    return {
        "candidate_type": candidate["candidate_type"],
        "candidate_id": candidate["candidate_id"],
        "repo_id": candidate["repo_id"],
        "label": candidate["label"],
        "category": candidate["category"],
        "status": candidate["status"],
        "evidence": candidate["evidence"],
        "sample": candidate["sample"],
        "supporting_weeks": candidate["supporting_weeks"],
    }


def _technology(con: duckdb.DuckDBPyConnection, ctx: ExportContext) -> dict:
    repositories, technologies, _ = _training_candidates(con, ctx.params)

    def growth_key(c: Mapping[str, Any]) -> tuple:
        value = c["evidence"]["contribution_growth_pct"]
        return (value is None, -(value or 0), c["label"])

    trending_repos = sorted((c for c in repositories if c["status"] == "ok"), key=growth_key)[
        :TRENDING_REPOSITORIES
    ]
    return {
        "rules_version": ctx.rules_version,
        "unclassified_label": "other",
        "categories": rows(
            con,
            "SELECT * FROM main.dash_technology_categories ORDER BY events DESC, category",
        ),
        "daily": rows(con, "SELECT * FROM main.dash_technology_daily ORDER BY date, category"),
        "trending": {
            "categories": [_momentum_signal(c) for c in sorted(technologies, key=growth_key)],
            "repositories": [_momentum_signal(c) for c in trending_repos],
        },
    }


HEALTH_COMPONENTS = (
    "merge_ratio",
    "review_intensity",
    "issue_closure_ratio",
    "contributor_breadth",
    "human_share",
    "top_contributor_share",
    "activity_growth_pct",
    "active_week_ratio",
)


def _scored_repository(row: Mapping[str, Any]) -> dict:
    return {
        "repo_id": row["repo_id"],
        "repository": row["repository"],
        "category": row["category"],
        "status": row["status"],
        "score": row["score"],
        "components": {k: row[k] for k in HEALTH_COMPONENTS},
        "sample": {
            "complete_weeks": row["complete_weeks"],
            "events": row["events"],
            "prs_opened": row["prs_opened"],
            "issues_opened": row["issues_opened"],
        },
        "reasons": list(row["reasons"] or []),
    }


def _health_rows(con: duckdb.DuckDBPyConnection) -> list[dict]:
    return rows(
        con,
        """
        SELECT * FROM main.dash_repository_health
        ORDER BY status = 'ok' DESC, score DESC NULLS LAST, window_events DESC, repo_id
        """,
    )


def _repository_health(con: duckdb.DuckDBPyConnection, params: AnalyticsParams) -> dict:
    h = params.health
    return {
        "window_weeks": h["window_weeks"],
        "thresholds": {
            "min_complete_weeks": h["min_complete_weeks"],
            "min_events": h["min_events"],
            "min_prs_opened": h["min_prs_opened"],
        },
        "weights": dict(sorted(h["weights"].items())),
        "caps": dict(sorted(h["caps"].items())),
        "window": _window_weeks(con, h["window_weeks"]),
        "repositories": [_scored_repository(r) for r in _health_rows(con)],
    }


def export_dashboards(
    con: duckdb.DuckDBPyConnection, ctx: ExportContext
) -> dict[str, ObjectPayload]:
    overview, overview_notes = _overview(con)
    datasets: dict[str, tuple[Any, list[str], int]] = {
        "overview": (overview, overview_notes, len(overview["daily"])),
        "contributors": (_contributors(con), [], 0),
        "pull_requests_issues": (
            _pull_requests_issues(con),
            [
                "Merges are PullRequestEvent action 'merged'; current GH Archive payloads do not "
                "carry pull_request merge fields."
            ],
            0,
        ),
        "technology": (
            _technology(con, ctx),
            ["Categories come from explicit name rules (config/technology_rules.yml)."],
            0,
        ),
        "repository_health": (_repository_health(con, ctx.params), [], 0),
        "training": (
            _training(con, ctx.params),
            [ctx.params.training["caveat"]] if ctx.params.training["caveat"] else [],
            0,
        ),
        "pipeline": (dict(ctx.pipeline), [], 0),
    }
    payloads = {}
    for name in DATASET_NAMES:
        data, notes, _ = datasets[name]
        row_count = _row_count(name, data)
        payloads[name] = _bounded(
            json_payload(
                name, _envelope(con, name, ctx, data, notes), ctx.work, row_count=row_count
            ),
            ctx.max_payload_bytes,
        )
    return payloads


def _row_count(name: str, data: Mapping[str, Any]) -> int:
    if name == "repository_health":
        return len(data["repositories"])
    if name == "training":
        return len(data["repositories"]) + len(data["technologies"])
    if name == "technology":
        return len(data["categories"])
    if name == "pipeline":
        return 1
    return len(data.get("daily", []))


# ---------------------------------------------------------------------------- repositories
_INDEX_JOIN = "INNER JOIN main.dash_repo_index AS i ON x.repo_id = i.repo_id"


def export_repositories(
    con: duckdb.DuckDBPyConnection, ctx: ExportContext
) -> tuple[ObjectPayload, dict[int, ObjectPayload]]:
    d = ctx.params.dashboard
    items = rows(
        con,
        "SELECT repo_id, repository, owner, category, total_events, active_days, "
        "last_active_date, shard FROM main.dash_repo_index ORDER BY total_events DESC, repo_id",
    )
    seen = con.execute(
        """
        SELECT count(DISTINCT d.repo_id)
        FROM main.mart_repository_daily AS d
        CROSS JOIN main.int_data_window AS w
        WHERE d.event_date BETWEEN w.window_start AND w.data_end
        """
    ).fetchone()[0]
    index = _envelope(
        con,
        "repositories",
        ctx,
        {
            "items": items,
            "total_repositories_seen": int(seen),
            "limit_applied": d["repo_index_top_n"],
            "shard_count": d["repo_shards"],
        },
    )
    index_payload = _bounded(
        json_payload("repositories", index, ctx.work, row_count=len(items)), ctx.max_payload_bytes
    )

    details = _repository_details(con, ctx, items)
    shards: dict[int, dict[str, Any]] = defaultdict(dict)
    for item in items:
        shards[int(item["shard"])][str(item["repo_id"])] = details[item["repo_id"]]
    shard_payloads: dict[int, ObjectPayload] = {}
    for shard, repositories in sorted(shards.items()):
        body = {
            "schema_version": 1,
            "shard": shard,
            "snapshot_version": ctx.version_id,
            "generated_at": ctx.generated_at,
            "repositories": repositories,
        }
        payload = json_payload(
            "repo_shard", body, ctx.work / "shards" / str(shard), row_count=len(repositories)
        )
        shard_payloads[shard] = _bounded(payload, ctx.max_payload_bytes)
    return index_payload, shard_payloads


def _group(rows_: list[dict], key: str = "repo_id") -> dict[Any, list[dict]]:
    grouped: dict[Any, list[dict]] = defaultdict(list)
    for row in rows_:
        grouped[row.pop(key)].append(row)
    return grouped


def _repository_details(
    con: duckdb.DuckDBPyConnection, ctx: ExportContext, items: list[dict]
) -> dict[int, dict]:
    daily = _group(
        rows(
            con,
            f"""
            SELECT x.repo_id, x.event_date AS date, x.total_events, x.active_actors,
                   x.active_other_actors AS active_human_actors, x.bot_events, x.prs_opened,
                   x.prs_merged, x.issues_opened, x.issue_closure_events AS issues_closed,
                   x.star_events AS stars, x.fork_events AS forks, x.release_events AS releases
            FROM main.mart_repository_daily AS x
            {_INDEX_JOIN}
            CROSS JOIN main.int_data_window AS w
            WHERE x.event_date BETWEEN w.window_start AND w.data_end
            ORDER BY x.repo_id, x.event_date
            """,
        )
    )
    retention = _group(
        rows(
            con,
            f"""
            SELECT x.repo_id, x.week_start,
                   coalesce(c.verified_coverage_status, 'missing') AS coverage_status,
                   x.current_contributors AS active_contributors,
                   x.previous_contributors, x.retained_contributors,
                   x.coverage_eligible_retention_pct AS retention_pct,
                   x.coverage_eligible_growth_pct AS growth_pct, x.reporting_status
            FROM main.mart_contributor_retention AS x
            {_INDEX_JOIN}
            CROSS JOIN main.int_data_window AS w
            LEFT JOIN main.mart_weekly_coverage AS c ON x.week_start = c.week_start
            WHERE x.week_start >= CAST(date_trunc('week', w.window_start) AS DATE)
            ORDER BY x.repo_id, x.week_start
            """,
        )
    )
    pr_counts: dict[int, dict[str, int]] = defaultdict(lambda: dict.fromkeys(PR_STATUSES, 0))
    for row in rows(
        con,
        f"SELECT x.repo_id, x.observed_status, count(*) AS n FROM main.mart_pr_lifecycle AS x "
        f"{_INDEX_JOIN} GROUP BY 1, 2",
    ):
        pr_counts[row["repo_id"]][row["observed_status"]] = int(row["n"])
    issue_counts: dict[int, dict[str, int]] = defaultdict(lambda: dict.fromkeys(ISSUE_STATUSES, 0))
    for row in rows(
        con,
        f"SELECT x.repo_id, x.observed_status, count(*) AS n FROM main.mart_issue_lifecycle AS x "
        f"{_INDEX_JOIN} GROUP BY 1, 2",
    ):
        issue_counts[row["repo_id"]][row["observed_status"]] = int(row["n"])
    merge_p50 = {
        row["repo_id"]: row["p50"]
        for row in rows(
            con,
            f"""
            SELECT x.repo_id, quantile_disc(x.merge_duration_seconds, 0.5) AS p50
            FROM main.mart_pr_lifecycle AS x {_INDEX_JOIN}
            WHERE x.duration_status = 'measurable' GROUP BY 1
            """,
        )
    }
    resolution_p50 = {
        row["repo_id"]: row["p50"]
        for row in rows(
            con,
            f"""
            SELECT x.repo_id, quantile_disc(x.resolution_duration_seconds, 0.5) AS p50
            FROM main.mart_issue_lifecycle AS x {_INDEX_JOIN}
            WHERE x.duration_status = 'measurable' GROUP BY 1
            """,
        )
    }
    health = {row["repo_id"]: _scored_repository(row) for row in _health_rows(con)}
    top = _group(
        rows(
            con,
            f"""
            WITH totals AS (
                SELECT x.repo_id, x.actor_id,
                       first(x.actor ORDER BY x.event_date DESC, x.last_observed_event DESC)
                           AS actor,
                       CAST(sum(x.qualifying_contribution_events) AS BIGINT)
                           AS qualifying_contribution_events,
                       count(DISTINCT x.event_date) AS active_days
                FROM main.mart_contributor_daily AS x
                {_INDEX_JOIN}
                CROSS JOIN main.int_data_window AS w
                WHERE x.event_date BETWEEN w.window_start AND w.data_end
                    AND x.qualifying_contribution_events > 0
                GROUP BY x.repo_id, x.actor_id
            ),
            ranked AS (
                SELECT *, row_number() OVER (
                    PARTITION BY repo_id
                    ORDER BY qualifying_contribution_events DESC, actor_id
                ) AS position
                FROM totals
            )
            SELECT repo_id, actor_id, actor, qualifying_contribution_events, active_days,
                   1 AS repositories
            FROM ranked
            WHERE position <= {TOP_CONTRIBUTORS_PER_REPO}
            ORDER BY repo_id, position
            """,
        )
    )
    details = {}
    for item in items:
        repo_id = item["repo_id"]
        details[repo_id] = {
            "repo_id": repo_id,
            "repository": item["repository"],
            "owner": item["owner"],
            "category": item["category"],
            "daily": daily.get(repo_id, []),
            "weekly_retention": retention.get(repo_id, []),
            "pr_summary": {**pr_counts[repo_id], "merge_p50_seconds": merge_p50.get(repo_id)},
            "issue_summary": {
                **issue_counts[repo_id],
                "resolution_p50_seconds": resolution_p50.get(repo_id),
            },
            "health": health.get(repo_id),
            "top_contributors": top.get(repo_id, []),
        }
    return details

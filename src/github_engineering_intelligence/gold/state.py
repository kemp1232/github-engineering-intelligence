"""Persisted Gold state (plan D6): daily marts and the compact lifecycle extract, stored
per month as Parquet objects so a run never rescans the full Silver history.

A run loads every state month into ``inputs.state_*``; dbt replaces the affected dates.
Afterwards only months that contain an affected date (or whose row count changed, e.g. the
lifecycle lookback dropped entities) get new objects; the others keep their references.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from github_engineering_intelligence.gold.serialize import ObjectPayload, parquet_payload
from github_engineering_intelligence.storage.base import ObjectStore, sha256_path


class StateIntegrityError(RuntimeError):
    pass


@dataclass(frozen=True)
class StateSpec:
    name: str
    model: str
    order_by: str
    columns: tuple[tuple[str, str], ...]

    @property
    def input_table(self) -> str:
        return f"inputs.state_{self.name}"

    @property
    def column_names(self) -> list[str]:
        return [name for name, _ in self.columns]


_COUNT = "BIGINT"
_TS = "TIMESTAMP"

STATE_SPECS: dict[str, StateSpec] = {
    "repository_daily": StateSpec(
        "repository_daily",
        "mart_repository_daily",
        "event_date, repo_id",
        (
            ("event_date", "DATE"),
            ("repo_id", "BIGINT"),
            ("repository", "VARCHAR"),
            *(
                (name, _COUNT)
                for name in (
                    "total_events",
                    "active_actors",
                    "active_other_actors",
                    "active_bot_actors",
                    "bot_events",
                    "other_events",
                    "star_events",
                    "fork_events",
                    "push_events",
                    "prs_opened",
                    "prs_merged",
                    "pr_closed_events",
                    "pr_reopened_events",
                    "issues_opened",
                    "issue_closure_events",
                    "issue_reopened_events",
                    "issue_comments",
                    "pr_review_events",
                    "pr_review_comments",
                    "release_events",
                )
            ),
            ("first_observed_event", _TS),
            ("last_observed_event", _TS),
            ("bot_activity_pct", "DOUBLE"),
        ),
    ),
    "contributor_daily": StateSpec(
        "contributor_daily",
        "mart_contributor_daily",
        "event_date, repo_id, actor_id",
        (
            ("event_date", "DATE"),
            ("repo_id", "BIGINT"),
            ("actor_id", "BIGINT"),
            ("repository", "VARCHAR"),
            ("actor", "VARCHAR"),
            *(
                (name, _COUNT)
                for name in (
                    "total_events",
                    "bot_events",
                    "other_events",
                    "prs_opened",
                    "prs_merged",
                    "pr_closed_events",
                    "pr_reopened_events",
                    "issues_opened",
                    "issue_closure_events",
                    "issue_reopened_events",
                    "issue_comments",
                    "pr_review_events",
                    "pr_review_comments",
                    "star_events",
                    "fork_events",
                    "push_events",
                    "release_events",
                    "contribution_events",
                    "bot_contribution_events",
                    "qualifying_contribution_events",
                )
            ),
            ("first_observed_event", _TS),
            ("last_observed_event", _TS),
            ("actor_classification", "VARCHAR"),
        ),
    ),
    "lifecycle_events": StateSpec(
        "lifecycle_events",
        "int_lifecycle_events",
        "event_date, event_id",
        (
            ("event_id", "VARCHAR"),
            ("event_type", "VARCHAR"),
            ("action", "VARCHAR"),
            ("event_at", _TS),
            ("event_date", "DATE"),
            ("repo_id", "BIGINT"),
            ("repo_name", "VARCHAR"),
            ("actor_id", "BIGINT"),
            ("actor_login", "VARCHAR"),
            ("issue_id", "BIGINT"),
            ("issue_number", "BIGINT"),
            ("issue_state", "VARCHAR"),
            ("issue_created_at", _TS),
            ("issue_closed_at", _TS),
            ("pr_id", "BIGINT"),
            ("pr_number", "BIGINT"),
        ),
    ),
    "event_type_daily": StateSpec(
        "event_type_daily",
        "dash_event_type_daily",
        "event_date, event_type",
        (
            ("event_date", "DATE"),
            ("event_type", "VARCHAR"),
            ("events", _COUNT),
            ("actors", _COUNT),
            ("repositories", _COUNT),
        ),
    ),
}


def state_table_ddl(spec: StateSpec) -> str:
    body = ", ".join(f"{name} {dtype}" for name, dtype in spec.columns)
    return f"CREATE TABLE {spec.input_table} ({body})"


def _quote_paths(paths: list[Path]) -> str:
    return "[" + ", ".join("'" + str(p).replace("'", "''") + "'" for p in paths) + "]"


def load_state(
    con: duckdb.DuckDBPyConnection,
    store: ObjectStore,
    work: Path,
    state_refs: Mapping[str, Mapping[str, Mapping[str, Any]]] | None,
) -> dict[str, int]:
    """Create ``inputs.state_*`` and fill them from the previous snapshot's month objects."""
    loaded: dict[str, int] = {}
    for name, spec in STATE_SPECS.items():
        con.execute(state_table_ddl(spec))
        refs = (state_refs or {}).get(name, {})
        files = []
        for month, ref in sorted(refs.items()):
            local = Path(work) / "state" / name / f"{month}.parquet"
            store.get_to_file(ref["key"], local)
            if sha256_path(local) != ref["sha256"]:
                raise StateIntegrityError(f"state object {ref['key']} does not match its sha256")
            files.append(local)
        if files:
            cols = ", ".join(spec.column_names)
            con.execute(
                f"INSERT INTO {spec.input_table} ({cols}) "
                f"SELECT {cols} FROM read_parquet({_quote_paths(files)})"
            )
            expected = sum(int(ref["row_count"]) for ref in refs.values())
            actual = con.execute(f"SELECT count(*) FROM {spec.input_table}").fetchone()[0]
            if actual != expected:
                raise StateIntegrityError(f"state {name}: {actual} rows, manifest says {expected}")
        loaded[name] = int(con.execute(f"SELECT count(*) FROM {spec.input_table}").fetchone()[0])
    return loaded


def check_state_schemas(con: duckdb.DuckDBPyConnection) -> None:
    """The dbt models must start with exactly the persisted column names and types
    (int_lifecycle_events appends derived flag columns that are not persisted)."""
    for spec in STATE_SPECS.values():
        actual = [
            (row[0], row[1])
            for row in con.execute(f"DESCRIBE SELECT * FROM main.{spec.model}").fetchall()
        ][: len(spec.columns)]
        if actual != list(spec.columns):
            raise StateIntegrityError(
                f"{spec.model} schema {actual} differs from state spec {list(spec.columns)}"
            )


def export_state(
    con: duckdb.DuckDBPyConnection,
    work: Path,
    *,
    full: bool,
    affected_dates: list[str],
    previous_refs: Mapping[str, Mapping[str, Mapping[str, Any]]] | None,
    threads: int,
    log: Callable[[str], None] = lambda _: None,
) -> tuple[dict[str, dict[str, dict[str, Any]]], list[ObjectPayload]]:
    """Month objects per state dataset: rewritten when needed, otherwise reused by ref."""
    affected_months = {d[:7] for d in affected_dates}
    refs: dict[str, dict[str, dict[str, Any]]] = {}
    payloads: list[ObjectPayload] = []
    for name, spec in STATE_SPECS.items():
        previous = dict((previous_refs or {}).get(name, {}))
        counts = {
            row[0]: int(row[1])
            for row in con.execute(
                f"SELECT strftime(event_date, '%Y-%m') AS month, count(*) "
                f"FROM main.{spec.model} GROUP BY 1"
            ).fetchall()
        }
        refs[name] = {}
        for month in sorted(set(counts) | set(previous)):
            count = counts.get(month, 0)
            if count == 0:
                continue  # month emptied (removed partitions / lookback)
            old = previous.get(month)
            if (
                not full
                and old is not None
                and month not in affected_months
                and int(old["row_count"]) == count
            ):
                refs[name][month] = dict(old)
                continue
            cols = ", ".join(spec.column_names)
            payload = parquet_payload(
                con,
                f"state_{name}",
                f"SELECT {cols} FROM main.{spec.model} "
                f"WHERE strftime(event_date, '%Y-%m') = '{month}' ORDER BY {spec.order_by}",
                Path(work) / "out" / "state" / name / f"{month}.parquet",
                threads=threads,
            )
            refs[name][month] = payload.ref()
            payloads.append(payload)
        log(f"state {name}: {len(refs[name])} months, {sum(counts.values())} rows")
    return refs, payloads

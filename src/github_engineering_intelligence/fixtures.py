"""Deterministic test / demo data (never used by production runs).

- ``materialize_events``: turns the hand-crafted JSON-lines fixtures in
  tests/fixtures/events/ (``YYYY-MM-DD-H.jsonl``) into GH Archive style ``.json.gz`` files.
- ``generate_synthetic``: tiny hourly archives over two complete Monday-start weeks plus a
  partial week, with repositories whose activity grows, stays flat or declines, so
  retention, repository health and training have complete-week evidence and the partial
  week shows the insufficient states.
"""

from __future__ import annotations

import gzip
import json
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

SYNTHETIC_START = date(2026, 11, 2)  # a Monday
SYNTHETIC_COMPLETE_WEEKS = 2
SYNTHETIC_PARTIAL_HOURS = 36
SYNTHETIC_SEED = 20261209


def archive_name(hour: datetime) -> str:
    return f"{hour:%Y-%m-%d}-{hour.hour}.json.gz"


def write_gzip_lines(path: Path, lines: list[str]) -> Path:
    """gzip with mtime=0 so identical content gives identical bytes."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(line + "\n" for line in lines).encode("utf-8")
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
        handle.write(data)
    return path


def materialize_events(source_dir: Path, out_dir: Path) -> list[Path]:
    """``YYYY-MM-DD-H.jsonl`` -> ``YYYY-MM-DD-H.json.gz`` (lines copied verbatim)."""
    written = []
    for path in sorted(Path(source_dir).glob("*.jsonl")):
        lines = path.read_text(encoding="utf-8").splitlines()
        written.append(write_gzip_lines(Path(out_dir) / f"{path.stem}.json.gz", lines))
    return written


# ---------------------------------------------------------------------------- synthetic
@dataclass(frozen=True)
class SyntheticRepo:
    repo_id: int
    name: str
    org_id: int | None
    rate: float  # mean events per hour in week 1
    trend: tuple[float, ...]  # multiplier per week
    contributors: tuple[int, ...]


HUMANS = {1000 + i: f"dev{i:02d}" for i in range(1, 41)}
BOTS = {49699333: "dependabot[bot]", 41898282: "github-actions[bot]", 29139614: "renovate[bot]"}

REPOS = (
    SyntheticRepo(
        101, "huggingface/transformers", 9001, 1.4, (1.0, 1.8, 2.2), tuple(range(1001, 1013))
    ),
    SyntheticRepo(102, "pytorch/pytorch", 9002, 1.2, (1.0, 1.4, 1.5), tuple(range(1008, 1020))),
    SyntheticRepo(
        103, "kubernetes/kubernetes", 9003, 1.3, (1.0, 1.0, 1.0), tuple(range(1015, 1027))
    ),
    SyntheticRepo(104, "facebook/react", 9004, 1.5, (1.2, 0.7, 0.5), tuple(range(1022, 1034))),
    SyntheticRepo(105, "duckdb/duckdb", 9005, 0.8, (1.0, 1.6, 1.9), tuple(range(1028, 1038))),
    SyntheticRepo(106, "rust-lang/rust", 9006, 1.0, (1.0, 1.1, 1.0), tuple(range(1030, 1041))),
    SyntheticRepo(107, "postgres/postgres", 9007, 0.6, (1.0, 0.9, 1.1), tuple(range(1001, 1008))),
    SyntheticRepo(108, "acme/widgets", None, 0.03, (1.0, 1.0, 1.0), (1039, 1040)),
)

# (event_type, action, weight)
EVENT_MIX: tuple[tuple[str, str | None, float], ...] = (
    ("PullRequestEvent", "opened", 14),
    ("PullRequestEvent", "merged", 9),
    ("PullRequestEvent", "closed", 3),
    ("PullRequestEvent", "reopened", 1),
    ("PullRequestEvent", "labeled", 4),
    ("PullRequestReviewEvent", "created", 10),
    ("PullRequestReviewCommentEvent", "created", 6),
    ("IssuesEvent", "opened", 7),
    ("IssuesEvent", "closed", 5),
    ("IssuesEvent", "reopened", 1),
    ("IssueCommentEvent", "created", 12),
    ("WatchEvent", "started", 9),
    ("ForkEvent", None, 3),
    ("ReleaseEvent", "published", 1),
)


@dataclass
class _RepoState:
    open_prs: list[tuple[int, int]] = field(default_factory=list)
    closed_prs: list[tuple[int, int]] = field(default_factory=list)
    open_issues: list[tuple[int, int, str]] = field(default_factory=list)
    closed_issues: list[tuple[int, int, str]] = field(default_factory=list)
    next_number: int = 1


class _Generator:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.next_id = 50_000_000_000
        self.state = {repo.repo_id: _RepoState() for repo in REPOS}

    def _event_id(self) -> str:
        self.next_id += 1
        return str(self.next_id)

    def _actor(self, repo: SyntheticRepo, bot_share: float = 0.12) -> tuple[int, str]:
        if self.rng.random() < bot_share:
            actor_id = self.rng.choice(sorted(BOTS))
            return actor_id, BOTS[actor_id]
        actor_id = self.rng.choice(repo.contributors)
        return actor_id, HUMANS[actor_id]

    def _base(self, repo: SyntheticRepo, kind: str, at: datetime, actor) -> dict[str, Any]:
        event: dict[str, Any] = {
            "id": self._event_id(),
            "type": kind,
            "actor": {"id": actor[0], "login": actor[1]},
            "repo": {"id": repo.repo_id, "name": repo.name},
            "payload": {},
            "public": True,
            "created_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if repo.org_id is not None:
            event["org"] = {"id": repo.org_id, "login": repo.name.split("/")[0]}
        return event

    def event(self, repo: SyntheticRepo, at: datetime) -> dict[str, Any]:
        weights = [w for _, _, w in EVENT_MIX]
        kind, action, _ = self.rng.choices(EVENT_MIX, weights=weights, k=1)[0]
        state = self.state[repo.repo_id]
        stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
        actor = self._actor(repo)
        if kind == "PullRequestEvent":
            if action in ("merged", "closed") and state.open_prs:
                pr = state.open_prs.pop(self.rng.randrange(len(state.open_prs)))
                if action == "closed":
                    state.closed_prs.append(pr)
            elif action == "reopened" and state.closed_prs:
                pr = state.closed_prs.pop(0)
                state.open_prs.append(pr)
            elif action == "labeled" and state.open_prs:
                pr = state.open_prs[0]
            else:
                action = "opened"
                pr = (repo.repo_id * 1_000_000 + state.next_number, state.next_number)
                state.next_number += 1
                state.open_prs.append(pr)
            event = self._base(repo, kind, at, actor)
            event["payload"] = {
                "action": action,
                "number": pr[1],
                "pull_request": {"id": pr[0], "number": pr[1]},
            }
            return event
        if kind == "IssuesEvent":
            if action == "closed" and state.open_issues:
                issue = state.open_issues.pop(0)
                state.closed_issues.append(issue)
                closed_at: str | None = stamp
                issue_state = "closed"
            elif action == "reopened" and state.closed_issues:
                issue = state.closed_issues.pop(0)
                state.open_issues.append(issue)
                closed_at, issue_state = None, "open"
            else:
                action = "opened"
                issue = (
                    repo.repo_id * 1_000_000 + 500_000 + state.next_number,
                    state.next_number,
                    stamp,
                )
                state.next_number += 1
                state.open_issues.append(issue)
                closed_at, issue_state = None, "open"
            event = self._base(repo, kind, at, actor)
            event["payload"] = {
                "action": action,
                "issue": {
                    "id": issue[0],
                    "number": issue[1],
                    "state": issue_state,
                    "created_at": issue[2],
                    "closed_at": closed_at,
                },
            }
            return event
        event = self._base(repo, kind, at, actor)
        if action is not None:
            event["payload"] = {"action": action}
        return event


def synthetic_hours(
    start: date = SYNTHETIC_START,
    complete_weeks: int = SYNTHETIC_COMPLETE_WEEKS,
    partial_hours: int = SYNTHETIC_PARTIAL_HOURS,
) -> list[datetime]:
    first = datetime(start.year, start.month, start.day)
    total = complete_weeks * 168 + partial_hours
    return [first + timedelta(hours=i) for i in range(total)]


def generate_synthetic(
    out_dir: Path,
    *,
    start: date = SYNTHETIC_START,
    complete_weeks: int = SYNTHETIC_COMPLETE_WEEKS,
    partial_hours: int = SYNTHETIC_PARTIAL_HOURS,
    seed: int = SYNTHETIC_SEED,
) -> list[Path]:
    """Write one small archive per hour; returns the paths in hour order."""
    if start.weekday() != 0:
        raise ValueError("synthetic data must start on a Monday")
    gen = _Generator(seed)
    first = datetime(start.year, start.month, start.day)
    paths = []
    for hour in synthetic_hours(start, complete_weeks, partial_hours):
        week = (hour - first).days // 7
        lines = []
        for repo in REPOS:
            multiplier = repo.trend[min(week, len(repo.trend) - 1)]
            expected = repo.rate * multiplier
            count = int(expected) + (1 if gen.rng.random() < expected - int(expected) else 0)
            for _ in range(count):
                at = hour + timedelta(minutes=gen.rng.randrange(60), seconds=gen.rng.randrange(60))
                lines.append(json.dumps(gen.event(repo, at), sort_keys=True))
        paths.append(write_gzip_lines(Path(out_dir) / archive_name(hour), lines))
    return paths


# ------------------------------------------------------------------ golden snapshot
FIXTURE_NOW = "2026-12-01T00:00:00Z"
FIXTURE_RUN_ID = "fixture"


def fixture_settings(root: Path, repo_root: Path | None = None, **overrides: str):
    from github_engineering_intelligence.config import load_settings

    repo_root = repo_root or Path(__file__).resolve().parents[2]
    root = Path(root)
    env = {
        "GEI_LOCAL_ROOT": str(root / "store"),
        "GEI_SQLITE_PATH": str(root / "metadata.db"),
        "GEI_DUCKDB_TEMP_DIR": str(root / "duck_tmp"),
        "GEI_WORK_DIR": str(root / "work"),
        "GEI_DUCKDB_THREADS": "1",
        "GEI_DUCKDB_MEMORY_LIMIT": "1GB",
        "GEI_BUDGETS_PATH": str(repo_root / "config" / "budgets.yml"),
        "GEI_ANALYTICS_PATH": str(repo_root / "config" / "analytics.yml"),
        "GEI_TECHNOLOGY_RULES_PATH": str(repo_root / "config" / "technology_rules.yml"),
        "GEI_FIXED_NOW": FIXTURE_NOW,
    }
    env.update(overrides)
    return load_settings(env)


def write_fixture_source(kind: str, out_dir: Path, repo_root: Path | None = None) -> list[Path]:
    repo_root = repo_root or Path(__file__).resolve().parents[2]
    if kind == "synthetic":
        return generate_synthetic(out_dir)
    if kind == "events":
        return materialize_events(repo_root / "tests" / "fixtures" / "events", out_dir)
    raise ValueError(f"unknown fixture kind {kind!r}")


def build_fixture_pipeline(root: Path, *, kind: str = "synthetic", repo_root: Path | None = None):
    """Bronze -> Silver -> Gold over a fixture in ``root``, deterministically (fixed clock
    ``FIXTURE_NOW`` and run id ``fixture``). Returns (settings, store, meta, gold_result);
    the caller closes ``meta.ex``."""
    from github_engineering_intelligence.gold.runner import run_gold
    from github_engineering_intelligence.ingestion.bronze import (
        DirectoryArchiveSource,
        ingest_hour,
    )
    from github_engineering_intelligence.metadata.executor import SqliteExecutor
    from github_engineering_intelligence.metadata.migrations import apply_migrations
    from github_engineering_intelligence.metadata.store import MetadataStore
    from github_engineering_intelligence.silver.builder import run_silver
    from github_engineering_intelligence.storage.local import LocalObjectStore

    settings = fixture_settings(root, repo_root)
    source_dir = Path(root) / "bronze_source"
    write_fixture_source(kind, source_dir, repo_root)
    executor = SqliteExecutor(settings.sqlite_path)
    apply_migrations(executor)
    fixed = settings.fixed_now
    meta = MetadataStore(executor, lambda: fixed)
    store = LocalObjectStore(settings.local_root)
    source = DirectoryArchiveSource(source_dir)
    for hour in source.available_hours():
        outcome = ingest_hour(
            hour,
            store=store,
            meta=meta,
            settings=settings,
            source=source,
            owner="fixture",
            min_valid_line_ratio=0.5,  # the hand-crafted fixture holds deliberate bad lines
        )
        if outcome.status != "success":
            raise RuntimeError(f"fixture ingest failed: {outcome}")
    run_silver(settings, store, meta, run_id=f"{FIXTURE_RUN_ID}-silver", log=lambda s: None)
    result = run_gold(settings, store, meta, run_id=FIXTURE_RUN_ID, log=lambda s: None)
    return settings, store, meta, result


def export_snapshot(store, out_dir: Path) -> list[str]:
    """Copy current.json, the current manifest and every referenced object into ``out_dir``
    as a tree mirroring the object keys. Returns the copied keys (sorted)."""
    from github_engineering_intelligence.gold.publisher import iter_refs
    from github_engineering_intelligence.gold.reader import read_current
    from github_engineering_intelligence.storage.keys import CURRENT_POINTER_KEY

    pointer, manifest = read_current(store)
    if pointer is None or manifest is None:
        raise RuntimeError("no published Gold snapshot to export")
    keys = {CURRENT_POINTER_KEY, str(pointer.body["manifest_key"])}
    keys.update(str(ref["key"]) for ref in iter_refs(manifest))
    out_dir = Path(out_dir)
    for key in sorted(keys):
        target = out_dir / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(store.get(key))
    return sorted(keys)

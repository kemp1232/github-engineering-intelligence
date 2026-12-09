"""Gold refresh planner (ported from scripts/plan_gold_refresh.py:plan_refresh, 70c251c).

Changes from legacy (plan C10):
- Removed or emptied Silver partitions are ordinary affected dates (incremental), because
  Gold keeps persisted state; only state schema or model changes force ``full_rebuild``.
- ``incremental_candidate`` is renamed ``incremental``.
- A partition whose Silver object was deleted by retention keeps its version, so it
  compares as unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Strategy = Literal["full_rebuild", "incremental", "coverage_only", "no_refresh"]


@dataclass(frozen=True)
class GoldSourceState:
    state_schema_version: int
    model_fingerprint: str
    coverage_fingerprint: str
    partitions: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_manifest(cls, manifest: Mapping[str, Any]) -> GoldSourceState:
        return cls(
            state_schema_version=int(manifest["state_schema_version"]),
            model_fingerprint=manifest["model_fingerprint"],
            coverage_fingerprint=manifest["coverage_fingerprint"],
            partitions={d: dict(v) for d, v in manifest["source"]["silver_partitions"].items()},
        )


@dataclass(frozen=True)
class RefreshPlan:
    strategy: Strategy
    reason: str
    affected_dates: list[str]
    new: list[str]
    modified: list[str]
    removed: list[str]
    unchanged: list[str]
    coverage_changed: bool


def _signature(partition: Mapping[str, Any]) -> tuple:
    return (partition.get("version"), partition.get("row_count"), partition.get("content_hash"))


def plan_refresh(current: GoldSourceState, previous: GoldSourceState | None) -> RefreshPlan:
    current_dates = set(current.partitions)
    if previous is None:
        return RefreshPlan(
            "full_rebuild",
            "no published Gold snapshot",
            sorted(current_dates),
            sorted(current_dates),
            [],
            [],
            [],
            True,
        )

    previous_dates = set(previous.partitions)
    new = current_dates - previous_dates
    removed = previous_dates - current_dates
    common = current_dates & previous_dates
    modified = {
        d for d in common if _signature(current.partitions[d]) != _signature(previous.partitions[d])
    }
    unchanged = common - modified
    coverage_changed = current.coverage_fingerprint != previous.coverage_fingerprint

    if current.state_schema_version != previous.state_schema_version:
        strategy, reason = "full_rebuild", "Gold state schema version changed"
    elif current.model_fingerprint != previous.model_fingerprint:
        strategy, reason = "full_rebuild", "Gold model definitions changed"
    elif new or modified or removed:
        strategy, reason = "incremental", "Silver partitions changed"
    elif coverage_changed:
        strategy, reason = "coverage_only", "archive coverage changed"
    else:
        strategy, reason = "no_refresh", "no tracked changes detected"

    if strategy == "full_rebuild":
        affected = sorted(current_dates | removed)
    elif strategy == "incremental":
        affected = sorted(new | modified | removed)
    else:
        affected = []
    return RefreshPlan(
        strategy,  # type: ignore[arg-type]
        reason,
        affected,
        sorted(new),
        sorted(modified),
        sorted(removed),
        sorted(unchanged),
        coverage_changed,
    )

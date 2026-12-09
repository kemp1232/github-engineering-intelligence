"""Storage and run budgets loaded from config/budgets.yml.

Loading budgets, the pre-upload storage check, an upload budget tracker, operation
estimates (R2 Class A/B, D1 rows) and the run deadline.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from github_engineering_intelligence.config import load_yaml
from github_engineering_intelligence.storage.base import ObjectStore

GB = 1_000_000_000
LAYER_PREFIXES = ("bronze/", "silver/", "gold/")


class BudgetExceededError(RuntimeError):
    pass


@dataclass(frozen=True)
class Budgets:
    r2_warn_bytes: int
    r2_hard_bytes: int
    r2_free_bytes: int
    max_archives_scheduled: int
    max_archives_backfill: int
    max_runtime_minutes: int
    gold_reserve_minutes: int
    lock_ttl_minutes: int
    stale_processing_minutes: int
    min_valid_line_ratio: float
    raw: Mapping[str, Any] = field(default_factory=dict)


def _positive(value: Any, name: str) -> float:
    number = float(value)
    if number <= 0:
        raise ValueError(f"budget {name} must be > 0")
    return number


def load_budgets(path: Path) -> Budgets:
    data = load_yaml(path)
    r2 = data.get("r2", {})
    pipeline = data.get("pipeline", {})
    ingest = data.get("ingest", {})
    warn = _positive(r2["warn_gb"], "r2.warn_gb")
    hard = _positive(r2["hard_gb"], "r2.hard_gb")
    free = _positive(r2["free_gb"], "r2.free_gb")
    if not warn <= hard <= free:
        raise ValueError("budgets must satisfy r2.warn_gb <= r2.hard_gb <= r2.free_gb")
    lock_ttl = _positive(pipeline["lock_ttl_minutes"], "lock_ttl")
    stale = _positive(pipeline["stale_processing_minutes"], "stale_processing")
    if stale > lock_ttl:
        # Otherwise a run that takes over an expired lock finds the dead run's archives
        # still leased (busy) until stale_processing_minutes pass.
        raise ValueError(
            "budgets must satisfy pipeline.stale_processing_minutes <= pipeline.lock_ttl_minutes"
        )
    ratio = float(ingest.get("min_valid_line_ratio", 0.99))
    if not 0 < ratio <= 1:
        raise ValueError("ingest.min_valid_line_ratio must be in (0, 1]")
    return Budgets(
        r2_warn_bytes=int(warn * GB),
        r2_hard_bytes=int(hard * GB),
        r2_free_bytes=int(free * GB),
        max_archives_scheduled=int(_positive(pipeline["max_archives_scheduled"], "scheduled")),
        max_archives_backfill=int(_positive(pipeline["max_archives_backfill"], "backfill")),
        max_runtime_minutes=int(_positive(pipeline["max_runtime_minutes"], "runtime")),
        gold_reserve_minutes=int(pipeline.get("gold_reserve_minutes", 15)),
        lock_ttl_minutes=int(lock_ttl),
        stale_processing_minutes=int(stale),
        min_valid_line_ratio=ratio,
        raw=data,
    )


@dataclass(frozen=True)
class BudgetDecision:
    level: Literal["ok", "warn", "hard_stop"]
    reason: str
    used_bytes: int
    planned_bytes: int


def _used_bytes(usage: Mapping[str, tuple[int, int]] | int) -> int:
    if isinstance(usage, int):
        return usage
    if "total" in usage:
        return int(usage["total"][1])
    return sum(int(bytes_) for _, bytes_ in usage.values())


def check_upload(
    usage: Mapping[str, tuple[int, int]] | int, planned_bytes: int, b: Budgets
) -> BudgetDecision:
    used = _used_bytes(usage)
    after = used + max(int(planned_bytes), 0)
    if after > b.r2_hard_bytes:
        return BudgetDecision(
            "hard_stop",
            f"storage would reach {after} bytes, above the hard limit {b.r2_hard_bytes}",
            used,
            planned_bytes,
        )
    if after > b.r2_warn_bytes:
        return BudgetDecision(
            "warn",
            f"storage would reach {after} bytes, above the warning level {b.r2_warn_bytes}",
            used,
            planned_bytes,
        )
    return BudgetDecision("ok", "within budget", used, planned_bytes)


def measure_storage(store: ObjectStore) -> dict[str, tuple[int, int]]:
    """Objects and bytes per layer prefix plus ``total`` (one list pass per prefix)."""
    usage: dict[str, tuple[int, int]] = {}
    total_objects = total_bytes = 0
    for prefix in LAYER_PREFIXES:
        objects = bytes_ = 0
        for info in store.list(prefix):
            objects += 1
            bytes_ += info.size
        usage[prefix] = (objects, bytes_)
        total_objects += objects
        total_bytes += bytes_
    usage["total"] = (total_objects, total_bytes)
    return usage


class UploadBudget:
    """Tracks bytes used during a run so every upload is checked before it happens."""

    def __init__(self, budgets: Budgets, used_bytes: int) -> None:
        self.budgets = budgets
        self.used_bytes = int(used_bytes)
        self.warnings: list[str] = []

    @classmethod
    def from_store(cls, budgets: Budgets, store: ObjectStore) -> UploadBudget:
        return cls(budgets, measure_storage(store)["total"][1])

    def reserve(self, planned_bytes: int) -> BudgetDecision:
        decision = check_upload(self.used_bytes, planned_bytes, self.budgets)
        if decision.level == "hard_stop":
            raise BudgetExceededError(decision.reason)
        if decision.level == "warn" and decision.reason not in self.warnings:
            self.warnings.append(decision.reason)
        self.used_bytes += int(planned_bytes)
        return decision


# ------------------------------------------------------------------ operations and runtime
@dataclass(frozen=True)
class OpsEstimate:
    """Rough per-run operation counts (R2 Class A = writes/lists, Class B = reads/heads)."""

    class_a: int
    class_b: int
    d1_rows_written: int

    def as_dict(self) -> dict[str, int]:
        return {
            "class_a": self.class_a,
            "class_b": self.class_b,
            "d1_rows_written": self.d1_rows_written,
        }


def estimate_operations(n_archives: int, n_partitions: int, n_gold_objects: int) -> OpsEstimate:
    """Upper-bound estimate used for reporting and the D1 daily write budget.

    Per archive: bronze PUT and HEAD, a quarantine PUT and the Silver read, plus about 4 D1
    rows (archive, transformation, quality). Per partition: Silver and duplicates PUT, HEAD,
    one GET for Gold inputs and about 2 D1 rows. Per Gold object: PUT and HEAD verification.
    Fixed: 3 list passes (storage budget), pointer and manifest operations and about 20 D1
    rows for publication, coverage and the run record.
    """
    archives, parts, gold = (max(int(v), 0) for v in (n_archives, n_partitions, n_gold_objects))
    class_a = 2 * archives + 2 * parts + gold + 5
    class_b = 2 * archives + 2 * parts + gold + 3
    d1_rows = 4 * archives + 2 * parts + 20
    return OpsEstimate(class_a, class_b, d1_rows)


def check_d1_rows(estimate: OpsEstimate, budgets: Budgets, rows_written_today: int = 0) -> None:
    limit = int((budgets.raw.get("d1") or {}).get("rows_written_per_day", 50_000))
    if rows_written_today + estimate.d1_rows_written > limit:
        raise BudgetExceededError(
            f"run would write about {estimate.d1_rows_written} D1 rows; "
            f"{rows_written_today} already written today, daily budget {limit}"
        )


class Deadline:
    """Run deadline: ingestion stops early enough to leave ``gold_reserve_minutes`` for Gold."""

    def __init__(
        self,
        started: datetime,
        budget_minutes: float,
        gold_reserve_minutes: float,
        clock: Callable[[], datetime],
    ) -> None:
        if budget_minutes <= 0:
            raise ValueError("budget_minutes must be > 0")
        self.started = started
        self.end = started + timedelta(minutes=budget_minutes)
        self.ingest_end = self.end - timedelta(minutes=min(gold_reserve_minutes, budget_minutes))
        self.clock = clock

    @classmethod
    def for_run(
        cls,
        budgets: Budgets,
        clock: Callable[[], datetime],
        budget_minutes: float | None = None,
    ) -> Deadline:
        """An override (``--budget-minutes``) can shorten the run but never exceed
        ``pipeline.max_runtime_minutes`` from config/budgets.yml."""
        minutes = budgets.max_runtime_minutes
        if budget_minutes is not None:
            minutes = min(budget_minutes, budgets.max_runtime_minutes)
        return cls(clock(), minutes, budgets.gold_reserve_minutes, clock)

    def ingest_allowed(self) -> bool:
        return self.clock() < self.ingest_end

    def expired(self) -> bool:
        return self.clock() >= self.end

    def remaining_minutes(self) -> float:
        return max((self.end - self.clock()).total_seconds() / 60, 0.0)

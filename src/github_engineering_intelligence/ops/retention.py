"""Object retention for Bronze, Silver and Gold (dry-run by default).

Rules (config/budgets.yml ``retention``):

- bronze: archive objects older than ``bronze_days`` whose archive was transformed with the
  recorded content hash and whose event dates are all folded into a published Gold
  snapshot at their current Silver version. Unreferenced bronze objects (left by an
  interrupted deletion) are removed after the superseded grace period.
- silver: current partition objects (and their duplicates) whose event date is older than
  ``silver_days`` and that are folded into the *current* published snapshot at their
  current version. Unreferenced silver objects (superseded versions, old duplicates,
  orphaned quarantine) are removed after ``silver_superseded_grace_days``.
- gold: objects and manifests not referenced by the current manifest or the
  ``keep_previous_manifests`` previous ones, after ``gold_grace_days``.
- ``gold/current.json`` is never deleted.

Metadata is marked before the object is deleted: an interruption leaves an unreferenced
object that the next run removes, never a record pointing at a missing object.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from github_engineering_intelligence.gold.publisher import iter_refs
from github_engineering_intelligence.gold.reader import read_current
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.ops.budgets import Budgets
from github_engineering_intelligence.silver.schema import SILVER_SCHEMA_VERSION
from github_engineering_intelligence.storage.base import ObjectNotFoundError, ObjectStore
from github_engineering_intelligence.storage.keys import (
    CURRENT_POINTER_KEY,
    snapshot_manifest_key,
)
from github_engineering_intelligence.timeutil import parse_hour, to_naive_utc

Layer = Literal["bronze", "silver", "gold"]


@dataclass(frozen=True)
class RetentionConfig:
    bronze_days: int = 14
    silver_days: int = 45
    keep_previous_manifests: int = 3
    gold_grace_days: int = 7
    silver_superseded_grace_days: int = 2

    @classmethod
    def from_budgets(cls, budgets: Budgets) -> RetentionConfig:
        raw = dict(budgets.raw.get("retention") or {})
        config = cls(**{k: int(v) for k, v in raw.items() if k in cls.__dataclass_fields__})
        for name, value in config.__dict__.items():
            if value < 0:
                raise ValueError(f"retention.{name} must be >= 0")
        return config


@dataclass(frozen=True)
class RetentionItem:
    key: str
    layer: Layer
    reason: str
    size: int
    archive_hour: str | None = None
    event_date: str | None = None


@dataclass
class RetentionPlan:
    now: str
    current_version_id: str | None
    kept_versions: list[str]
    deletions: list[RetentionItem] = field(default_factory=list)
    protected: list[tuple[str, str]] = field(default_factory=list)

    @property
    def bytes_to_free(self) -> int:
        return sum(item.size for item in self.deletions)

    def summary(self) -> dict[str, Any]:
        by_layer: dict[str, dict[str, int]] = {}
        for item in self.deletions:
            entry = by_layer.setdefault(item.layer, {"objects": 0, "bytes": 0})
            entry["objects"] += 1
            entry["bytes"] += item.size
        return {
            "now": self.now,
            "current_version_id": self.current_version_id,
            "kept_versions": self.kept_versions,
            "deletions": by_layer,
            "bytes_to_free": self.bytes_to_free,
            "protected": len(self.protected),
        }


@dataclass
class RetentionReport:
    applied: bool
    deleted: list[str] = field(default_factory=list)
    bytes_freed: int = 0
    errors: list[str] = field(default_factory=list)


def _age_days(now: datetime, then: datetime) -> float:
    return (now - to_naive_utc(then)).total_seconds() / 86400


def _kept_manifests(
    store: ObjectStore, current: Mapping[str, Any] | None, keep_previous: int
) -> list[Mapping[str, Any]]:
    """The current manifest followed by up to ``keep_previous`` previous ones."""
    manifests: list[Mapping[str, Any]] = []
    manifest = current
    while manifest is not None and len(manifests) <= keep_previous:
        manifests.append(manifest)
        previous = manifest.get("previous_version_id")
        if not previous:
            break
        try:
            manifest = json.loads(store.get(snapshot_manifest_key(previous)))
        except ObjectNotFoundError:
            break
    return manifests


def plan_retention(
    store: ObjectStore,
    meta: MetadataStore,
    budgets: Budgets,
    now: datetime,
    config: RetentionConfig | None = None,
) -> RetentionPlan:
    cfg = config or RetentionConfig.from_budgets(budgets)
    now = to_naive_utc(now)
    today = now.date()
    pointer, manifest = read_current(store)
    kept = _kept_manifests(store, manifest, cfg.keep_previous_manifests)
    current_version = pointer.version_id if pointer else None
    plan = RetentionPlan(
        now=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        current_version_id=current_version,
        kept_versions=[str(m["version_id"]) for m in kept],
    )
    plan.protected.append((CURRENT_POINTER_KEY, "current pointer"))

    archives = {a.archive_hour: a for a in meta.list_archives()}
    transformations = meta.get_transformations()
    partitions = meta.get_silver_partitions()

    def fully_folded(event_date: str) -> bool:
        p = partitions.get(event_date)
        return (
            p is not None
            and p.folded_version is not None
            and p.folded_version >= p.version
            and p.folded_gold_version is not None
        )

    # ------------------------------------------------------------------ bronze
    listed = {info.key: info for info in store.list("bronze/")}
    referenced_bronze: set[str] = set()
    for hour, archive in sorted(archives.items()):
        if not archive.object_key or archive.object_deleted_at is not None:
            continue
        referenced_bronze.add(archive.object_key)
        info = listed.get(archive.object_key)
        if info is None:
            continue
        t = transformations.get(hour)
        age = (today - parse_hour(hour).date()).days
        if age <= cfg.bronze_days:
            plan.protected.append((archive.object_key, f"bronze younger than {cfg.bronze_days}d"))
        elif archive.status != "success":
            plan.protected.append((archive.object_key, f"archive status {archive.status}"))
        elif (
            t is None
            or t.content_hash != archive.content_hash
            or t.silver_version != SILVER_SCHEMA_VERSION
        ):
            plan.protected.append((archive.object_key, "not transformed with the current hash"))
        elif not all(fully_folded(d) for d in t.event_dates):
            plan.protected.append((archive.object_key, "event dates not folded into Gold"))
        else:
            plan.deletions.append(
                RetentionItem(
                    archive.object_key,
                    "bronze",
                    f"older than {cfg.bronze_days}d, transformed and folded",
                    info.size,
                    archive_hour=hour,
                )
            )
    for key, info in sorted(listed.items()):
        if key in referenced_bronze:
            continue
        if _age_days(now, info.last_modified) > cfg.silver_superseded_grace_days:
            plan.deletions.append(RetentionItem(key, "bronze", "unreferenced", info.size))
        else:
            plan.protected.append((key, "unreferenced but within grace period"))

    # ------------------------------------------------------------------ silver
    listed = {info.key: info for info in store.list("silver/")}
    referenced_silver: set[str] = set()
    for event_date, p in sorted(partitions.items()):
        keys = [k for k in (p.object_key, p.duplicates_key) if k]
        if p.object_deleted_at is not None or not keys:
            continue
        referenced_silver.update(keys)
        age = (today - date.fromisoformat(event_date)).days
        if age <= cfg.silver_days:
            reason = f"silver younger than {cfg.silver_days}d"
        elif current_version is None or p.folded_gold_version != current_version:
            reason = "not folded into the current published snapshot"
        elif p.folded_version is None or p.folded_version < p.version:
            reason = "current version not folded"
        else:
            for key in keys:
                if key in listed:
                    plan.deletions.append(
                        RetentionItem(
                            key,
                            "silver",
                            f"older than {cfg.silver_days}d and folded into {current_version}",
                            listed[key].size,
                            event_date=event_date,
                        )
                    )
            continue
        plan.protected.extend((key, reason) for key in keys)
    for t in transformations.values():
        if t.quarantine_key:
            referenced_silver.add(t.quarantine_key)
            plan.protected.append((t.quarantine_key, "quarantine of a current transformation"))
    for key, info in sorted(listed.items()):
        if key in referenced_silver:
            continue
        if _age_days(now, info.last_modified) > cfg.silver_superseded_grace_days:
            plan.deletions.append(RetentionItem(key, "silver", "superseded", info.size))
        else:
            plan.protected.append((key, "superseded but within grace period"))

    # ------------------------------------------------------------------ gold
    referenced_gold = {CURRENT_POINTER_KEY}
    for m in kept:
        referenced_gold.add(snapshot_manifest_key(str(m["version_id"])))
        referenced_gold.update(str(ref["key"]) for ref in iter_refs(m))
    for info in sorted(store.list("gold/"), key=lambda i: i.key):
        if info.key in referenced_gold:
            if info.key != CURRENT_POINTER_KEY:
                plan.protected.append((info.key, "referenced by a kept manifest"))
            continue
        if _age_days(now, info.last_modified) > cfg.gold_grace_days:
            plan.deletions.append(
                RetentionItem(info.key, "gold", "not referenced by kept manifests", info.size)
            )
        else:
            plan.protected.append((info.key, f"unreferenced but within {cfg.gold_grace_days}d"))
    return plan


def apply_retention(
    plan: RetentionPlan,
    store: ObjectStore,
    meta: MetadataStore,
    *,
    apply: bool = False,
) -> RetentionReport:
    """Delete the planned objects. Without ``apply=True`` nothing changes."""
    report = RetentionReport(applied=apply)
    if not apply:
        return report
    if any(item.key == CURRENT_POINTER_KEY for item in plan.deletions):  # defensive
        raise RuntimeError("retention plan must never delete the current pointer")
    pointer, _ = read_current(store)
    current = pointer.version_id if pointer else None
    if current != plan.current_version_id:
        raise RuntimeError(
            f"current snapshot changed from {plan.current_version_id} to {current}; re-plan"
        )
    hours = sorted({i.archive_hour for i in plan.deletions if i.archive_hour})
    dates = sorted({i.event_date for i in plan.deletions if i.event_date})
    if hours:
        meta.mark_bronze_deleted(hours)
    if dates:
        meta.mark_silver_object_deleted(dates)
    for item in plan.deletions:
        try:
            store.delete(item.key)
        except ObjectNotFoundError:
            pass
        except Exception as error:  # keep going; the object stays unreferenced
            report.errors.append(f"{item.key}: {type(error).__name__}: {error}")
            continue
        report.deleted.append(item.key)
        report.bytes_freed += item.size
    return report

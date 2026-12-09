"""Retention planning and application (critical: never delete data still needed)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from conftest import REPO_ROOT
from helpers.bronze_factory import make_event

from github_engineering_intelligence.ops.budgets import load_budgets
from github_engineering_intelligence.ops.retention import (
    RetentionConfig,
    apply_retention,
    plan_retention,
)
from github_engineering_intelligence.storage.keys import (
    CURRENT_POINTER_KEY,
    gold_object_key,
    snapshot_manifest_key,
)

BUDGETS = load_budgets(REPO_ROOT / "config" / "budgets.yml")
H0 = datetime(2026, 9, 1, 10)
H1 = datetime(2026, 9, 2, 10)
FAR = datetime(2027, 3, 1)  # everything is older than every threshold


def ev(at: str) -> dict:
    return make_event(created_at=at)


def _put_snapshot(store, n: int, previous: str | None) -> tuple[str, str]:
    """Write a minimal manifest with one dataset object and move the pointer to it."""
    version = f"2026100{n}T000000Z-0000000{n}"
    data = f"dataset {n}".encode()
    obj_key = gold_object_key("overview", hashlib.sha256(data).hexdigest(), "json")
    store.put(obj_key, data)
    manifest = {
        "version_id": version,
        "previous_version_id": previous,
        "state": {},
        "datasets": {"overview": {"key": obj_key, "size": len(data)}},
        "repo_shards": {"objects": {}},
    }
    body = json.dumps(manifest).encode()
    store.put(snapshot_manifest_key(version), body)
    pointer = {
        "pointer_version": 1,
        "version_id": version,
        "manifest_key": snapshot_manifest_key(version),
        "manifest_sha256": hashlib.sha256(body).hexdigest(),
        "published_at": "2026-10-01T00:00:00Z",
    }
    store.put(CURRENT_POINTER_KEY, json.dumps(pointer).encode())
    return version, obj_key


def _setup(env, fold=True):
    env.add(H0, [ev("2026-09-01T10:01:00Z")])
    env.add(H1, [ev("2026-09-02T10:01:00Z")])
    env.run()
    version, _ = _put_snapshot(env.store, 1, None)
    if fold:
        parts = env.meta.get_silver_partitions()
        env.meta.mark_partitions_folded({d: p.version for d, p in parts.items()}, version)
    return version


def _keys(plan, layer):
    return sorted(i.key for i in plan.deletions if i.layer == layer)


def test_dry_run_default_no_deletes(env):
    _setup(env)
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR)
    assert plan.deletions
    before = sorted(i.key for p in ("bronze/", "silver/", "gold/") for i in env.store.list(p))
    report = apply_retention(plan, env.store, env.meta)
    assert not report.applied and not report.deleted
    after = sorted(i.key for p in ("bronze/", "silver/", "gold/") for i in env.store.list(p))
    assert after == before


def test_bronze_only_after_transformed_and_folded(env):
    _setup(env, fold=False)
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR)
    assert _keys(plan, "bronze") == []
    reasons = {r for k, r in plan.protected if k.startswith("bronze/")}
    assert "event dates not folded into Gold" in reasons
    # A young archive is protected even when folded.
    parts = env.meta.get_silver_partitions()
    env.meta.mark_partitions_folded({d: p.version for d, p in parts.items()}, "x")
    young = plan_retention(env.store, env.meta, BUDGETS, H1 + timedelta(days=3))
    assert _keys(young, "bronze") == []
    old = plan_retention(env.store, env.meta, BUDGETS, FAR)
    assert len(_keys(old, "bronze")) == 2


def test_silver_not_deleted_until_folded_into_published(env):
    _setup(env, fold=False)
    parts = env.meta.get_silver_partitions()
    # Folded into a version that is not the current pointer -> protected.
    env.meta.mark_partitions_folded({d: p.version for d, p in parts.items()}, "other-version")
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR)
    current_keys = {p.object_key for p in parts.values()}
    assert not current_keys & set(_keys(plan, "silver"))
    version = plan.current_version_id
    env.meta.mark_partitions_folded({d: p.version for d, p in parts.items()}, version)
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR)
    assert current_keys <= set(_keys(plan, "silver"))
    # Younger than silver_days -> protected.
    plan = plan_retention(env.store, env.meta, BUDGETS, H1 + timedelta(days=40))
    assert not current_keys & set(_keys(plan, "silver"))


def test_never_deletes_current_or_previous_3_manifest_objects(env):
    _setup(env)
    previous = None
    objects = {}
    for n in range(1, 7):
        previous, obj = _put_snapshot(env.store, n, previous)
        objects[n] = (previous, obj)
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR)
    deleted = set(_keys(plan, "gold"))
    assert plan.kept_versions == [objects[n][0] for n in (6, 5, 4, 3)]
    for n in (3, 4, 5, 6):
        version, obj = objects[n]
        assert obj not in deleted
        assert snapshot_manifest_key(version) not in deleted
    for n in (1, 2):
        version, obj = objects[n]
        assert obj in deleted
        assert snapshot_manifest_key(version) in deleted


def test_grace_period_respected(env):
    _setup(env)
    previous = None
    for n in range(1, 6):
        previous, _ = _put_snapshot(env.store, n, previous)
    now = datetime.now()  # objects were just written
    plan = plan_retention(env.store, env.meta, BUDGETS, now)
    assert _keys(plan, "gold") == []
    zero = RetentionConfig(gold_grace_days=0)
    plan = plan_retention(env.store, env.meta, BUDGETS, now + timedelta(minutes=1), zero)
    assert len(_keys(plan, "gold")) == 2  # snapshot 1: manifest + object


def test_current_pointer_never_deleted(env):
    _setup(env)
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR, RetentionConfig(0, 0, 0, 0, 0))
    assert CURRENT_POINTER_KEY not in {i.key for i in plan.deletions}
    assert (CURRENT_POINTER_KEY, "current pointer") in plan.protected
    apply_retention(plan, env.store, env.meta, apply=True)
    assert env.store.head(CURRENT_POINTER_KEY) is not None


def test_apply_deletes_and_marks_d1(env):
    _setup(env)
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR)
    report = apply_retention(plan, env.store, env.meta, apply=True)
    assert report.applied and not report.errors
    assert sorted(report.deleted) == sorted(i.key for i in plan.deletions)
    for key in report.deleted:
        assert env.store.head(key) is None
    archives = env.meta.list_archives()
    assert all(a.object_deleted_at for a in archives)
    parts = env.meta.get_silver_partitions()
    assert all(p.object_deleted_at for p in parts.values())
    # A second plan finds nothing more to delete in bronze/silver.
    again = plan_retention(env.store, env.meta, BUDGETS, FAR)
    assert _keys(again, "bronze") == [] and _keys(again, "silver") == []


def test_apply_refuses_when_pointer_moved(env):
    version = _setup(env)
    plan = plan_retention(env.store, env.meta, BUDGETS, FAR)
    _put_snapshot(env.store, 2, version)
    try:
        apply_retention(plan, env.store, env.meta, apply=True)
    except RuntimeError as error:
        assert "re-plan" in str(error)
    else:  # pragma: no cover
        raise AssertionError("expected a refusal")

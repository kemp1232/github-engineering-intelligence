"""Critical: atomic Gold publication (failpoints, CAS, no-op, validation, reader isolation)."""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from helpers.gold_env import GoldEnv

from github_engineering_intelligence.gold.publisher import SnapshotValidationError
from github_engineering_intelligence.gold.reader import read_current, read_dataset
from github_engineering_intelligence.ops.failpoints import InjectedFailure
from github_engineering_intelligence.storage.keys import CURRENT_POINTER_KEY

pytestmark = pytest.mark.integration

H = [
    datetime(2026, 11, 8, 22),
    datetime(2026, 11, 8, 23),
    datetime(2026, 11, 9, 0),
    datetime(2026, 11, 9, 12),
    datetime(2026, 11, 10, 3),
    datetime(2026, 11, 10, 4),
]


def _statuses(env) -> dict[str, str]:
    return {r.version_id: r.status for r in env.meta.list_publications(limit=100)}


def test_first_publish_then_noop(tmp_path, clock):
    env = GoldEnv(tmp_path, clock)
    for hour in H[:3]:
        env.add_fixture(hour)
    env.run()
    assert env.store.head(CURRENT_POINTER_KEY) is None
    result = env.gold()
    assert result.status == "published"
    assert env.pointer_version() == result.version_id
    assert env.meta.get_published().version_id == result.version_id
    assert env.dataset("overview")["snapshot_version"] == result.version_id

    # Identical input: the plan is no_refresh and nothing is written.
    before, rows = env.object_keys(), _statuses(env)
    again = env.gold()
    assert again.status == "no_refresh"
    # Forcing a rebuild of identical content is a no-op too.
    forced = env.gold(force_full=True)
    assert forced.status == "noop"
    assert env.object_keys() == before
    assert _statuses(env) == rows


def test_failpoints_keep_old_snapshot_and_recover(tmp_path, clock, monkeypatch):
    env = GoldEnv(tmp_path, clock)
    for hour in H[:3]:
        env.add_fixture(hour)
    env.run()
    old = env.gold().version_id
    old_overview = read_dataset(env.store, "overview")
    env.add_fixture(H[3])
    env.run()

    for point in ("after_gold_upload", "before_pointer"):
        monkeypatch.setenv("GEI_FAIL_AT", point)
        with pytest.raises(InjectedFailure):
            env.gold()
        assert env.pointer_version() == old, point
        assert read_dataset(env.store, "overview") == old_overview
        assert env.meta.get_published().version_id == old

    monkeypatch.setenv("GEI_FAIL_AT", "after_pointer")
    with pytest.raises(InjectedFailure):
        env.gold()
    moved = env.pointer_version()
    assert moved != old
    # The pointer advanced but metadata has not caught up yet.
    assert env.meta.get_published().version_id == old

    monkeypatch.delenv("GEI_FAIL_AT")
    result = env.gold()
    assert any("marked" in action for action in result.reconcile_actions)
    assert env.meta.get_published().version_id == moved
    statuses = _statuses(env)
    assert statuses[old] == "superseded"
    assert "staged" not in statuses.values() and "validated" not in statuses.values()
    assert result.status in ("no_refresh", "noop")
    parts = env.meta.get_silver_partitions()
    assert all(p.folded_gold_version == moved for p in parts.values())


def test_concurrent_publisher_loses_cas(tmp_path, clock):
    env = GoldEnv(tmp_path, clock)
    for hour in H[:3]:
        env.add_fixture(hour)
    env.run()
    env.gold()
    env.add_fixture(H[3])
    env.run()

    store = env.store
    original = store.put_if_match

    def racing_put_if_match(key, data, etag, **kwargs):
        if key == CURRENT_POINTER_KEY:
            # Another publisher rewrites the pointer between our read and our CAS.
            body = json.loads(store.get(CURRENT_POINTER_KEY))
            store.put(CURRENT_POINTER_KEY, json.dumps({**body, "published_at": "x"}).encode())
        return original(key, data, etag, **kwargs)

    store.put_if_match = racing_put_if_match
    pointer_before, _ = read_current(store)
    result = env.gold()
    store.put_if_match = original
    assert result.status == "cas_lost"
    assert env.pointer_version() == pointer_before.version_id
    assert _statuses(env)[result.version_id] == "failed"


def test_validation_failure_blocks_pointer(tmp_path, clock):
    env = GoldEnv(tmp_path, clock)
    for hour in H[:3]:
        env.add_fixture(hour)
    env.run()
    old = env.gold().version_id
    env.add_fixture(H[4])
    env.run()

    store = env.store
    original = store.put_if_absent

    def tampering_put_if_absent(key, data, **kwargs):
        info = original(key, data, **kwargs)
        if key.startswith("gold/objects/overview/") or "/overview/" in key:
            store.put(key, b'{"tampered":true}')
        return info

    store.put_if_absent = tampering_put_if_absent
    with pytest.raises(SnapshotValidationError):
        env.gold()
    store.put_if_absent = original
    assert env.pointer_version() == old
    assert env.meta.get_published().version_id == old


def test_reader_never_mixed(tmp_path, clock, monkeypatch):
    """At every failpoint the reader resolves one consistent snapshot."""
    env = GoldEnv(tmp_path, clock)
    for hour in H[:3]:
        env.add_fixture(hour)
    env.run()
    env.gold()

    def consistent() -> str:
        pointer, manifest = read_current(env.store)
        for name in ("overview", "training", "pipeline"):
            body = json.loads(read_dataset(env.store, name))
            assert body["snapshot_version"] == manifest["version_id"] == pointer.version_id
        return pointer.version_id

    first = consistent()
    for i, point in enumerate(("after_gold_upload", "before_pointer", "after_pointer")):
        env.add_fixture(H[3 + i])
        env.run()
        monkeypatch.setenv("GEI_FAIL_AT", point)
        with pytest.raises(InjectedFailure):
            env.gold()
        monkeypatch.delenv("GEI_FAIL_AT")
        version = consistent()
        assert (version == first) == (point != "after_pointer")

import hashlib
import os
import threading

import pytest

from github_engineering_intelligence.storage.base import (
    InvalidKeyError,
    ObjectNotFoundError,
    PreconditionFailedError,
)
from github_engineering_intelligence.storage.local import LocalObjectStore


def test_put_get_roundtrip(store, tmp_path):
    info = store.put("bronze/a.bin", b"hello", metadata={"source_url": "x"})
    assert store.get("bronze/a.bin") == b"hello"
    assert info.sha256 == hashlib.sha256(b"hello").hexdigest() == info.etag
    head = store.head("bronze/a.bin")
    assert head.size == 5 and head.sha256 == info.sha256 and head.metadata == {"source_url": "x"}

    source = tmp_path / "payload.bin"
    source.write_bytes(b"from file")
    store.put("bronze/b.bin", source)
    target = tmp_path / "out" / "b.bin"
    assert store.get_to_file("bronze/b.bin", target).size == 9
    assert target.read_bytes() == b"from file"


def test_head_missing_returns_none(store):
    assert store.head("silver/none.parquet") is None
    with pytest.raises(ObjectNotFoundError):
        store.get("silver/none.parquet")


def test_put_if_absent_conflict(store):
    store.put_if_absent("gold/x.json", b"1")
    with pytest.raises(PreconditionFailedError):
        store.put_if_absent("gold/x.json", b"2")
    assert store.get("gold/x.json") == b"1"


def test_put_if_match_success_and_conflict(store):
    first = store.put("gold/current.json", b"v1")
    second = store.put_if_match("gold/current.json", b"v2", first.etag)
    assert store.get("gold/current.json") == b"v2"
    with pytest.raises(PreconditionFailedError):
        store.put_if_match("gold/current.json", b"v3", first.etag)  # stale etag
    assert store.get("gold/current.json") == b"v2"
    assert store.head("gold/current.json").etag == second.etag


def test_put_if_match_missing_object(store):
    with pytest.raises(PreconditionFailedError):
        store.put_if_match("gold/current.json", b"v1", "0" * 64)
    assert store.head("gold/current.json") is None


def test_list_prefix_sorted(store):
    for key in ["silver/b/2", "silver/a/1", "bronze/z", "silver/b/1"]:
        store.put(key, key.encode())
    assert [i.key for i in store.list("silver/")] == ["silver/a/1", "silver/b/1", "silver/b/2"]
    assert [i.key for i in store.list("")] == ["bronze/z", "silver/a/1", "silver/b/1", "silver/b/2"]
    assert list(store.list("gold/")) == []


def test_delete_idempotent(store):
    store.put("bronze/a", b"x")
    store.delete("bronze/a")
    store.delete("bronze/a")
    assert store.head("bronze/a") is None


@pytest.mark.parametrize(
    "key", ["../etc/passwd", "/abs/key", "a//b", "a/../b", "a/", "", ".meta/x", "a b", "x" * 513]
)
def test_invalid_keys_rejected(store, key):
    with pytest.raises(InvalidKeyError):
        store.put(key, b"x")


def test_atomic_write_no_partial_on_error(store, monkeypatch):
    real_replace = os.replace

    def failing_replace(src, dst):
        if str(dst).endswith("bronze/a.bin"):
            raise OSError("disk full")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", failing_replace)
    with pytest.raises(OSError):
        store.put("bronze/a.bin", b"payload")
    monkeypatch.setattr(os, "replace", real_replace)
    assert store.head("bronze/a.bin") is None
    assert list((store.root / ".tmp").iterdir()) == []


def test_concurrent_put_if_absent_one_winner(tmp_path):
    root = tmp_path / "store"
    stores = [LocalObjectStore(root) for _ in range(8)]
    results: list[str] = []
    barrier = threading.Barrier(len(stores))

    def worker(index: int) -> None:
        barrier.wait()
        try:
            stores[index].put_if_absent("gold/current.json", str(index).encode())
            results.append("won")
        except PreconditionFailedError:
            results.append("lost")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(stores))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count("won") == 1
    assert results.count("lost") == len(stores) - 1

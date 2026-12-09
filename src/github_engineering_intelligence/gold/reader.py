"""Snapshot readers: current.json -> manifest -> immutable objects (never a mix)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from github_engineering_intelligence.storage.base import ObjectNotFoundError, ObjectStore
from github_engineering_intelligence.storage.keys import (
    CURRENT_POINTER_KEY,
    VERSION_ID_RE,
    snapshot_manifest_key,
)

POINTER_VERSION = 1


class SnapshotError(RuntimeError):
    pass


@dataclass(frozen=True)
class PointerState:
    etag: str
    body: dict[str, Any]

    @property
    def version_id(self) -> str:
        return self.body["version_id"]


def _check_pointer(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict) or body.get("pointer_version") != POINTER_VERSION:
        raise SnapshotError("current.json has an unsupported format")
    version = body.get("version_id")
    if not isinstance(version, str) or not VERSION_ID_RE.match(version):
        raise SnapshotError("current.json has an invalid version_id")
    if body.get("manifest_key") != snapshot_manifest_key(version):
        raise SnapshotError("current.json manifest_key does not match its version")
    return body


def read_pointer(store: ObjectStore, attempts: int = 3) -> PointerState | None:
    """The pointer body together with the etag of exactly that body."""
    for _ in range(attempts):
        before = store.head(CURRENT_POINTER_KEY)
        if before is None:
            return None
        try:
            data = store.get(CURRENT_POINTER_KEY)
        except ObjectNotFoundError:
            continue
        after = store.head(CURRENT_POINTER_KEY)
        if after is not None and after.etag == before.etag:
            return PointerState(before.etag, _check_pointer(json.loads(data)))
    raise SnapshotError("current.json kept changing while it was read")


def read_manifest(store: ObjectStore, pointer: PointerState) -> dict[str, Any]:
    data = store.get(pointer.body["manifest_key"])
    if hashlib.sha256(data).hexdigest() != pointer.body["manifest_sha256"]:
        raise SnapshotError("manifest does not match the sha256 recorded in current.json")
    manifest = json.loads(data)
    if manifest.get("version_id") != pointer.version_id:
        raise SnapshotError("manifest version differs from the pointer")
    return manifest


def read_current(store: ObjectStore) -> tuple[PointerState | None, dict[str, Any] | None]:
    pointer = read_pointer(store)
    if pointer is None:
        return None, None
    return pointer, read_manifest(store, pointer)


def read_object(store: ObjectStore, ref: dict[str, Any]) -> bytes:
    key = ref["key"]
    if not key.startswith("gold/objects/"):
        raise SnapshotError(f"object key outside gold/objects: {key!r}")
    data = store.get(key)
    if hashlib.sha256(data).hexdigest() != ref["sha256"]:
        raise SnapshotError(f"object {key} does not match its sha256")
    return data


def read_dataset(store: ObjectStore, name: str) -> bytes:
    _, manifest = read_current(store)
    if manifest is None:
        raise SnapshotError("no published snapshot")
    ref = manifest["datasets"].get(name)
    if ref is None:
        raise SnapshotError(f"dataset {name!r} not in the current snapshot")
    return read_object(store, ref)


def read_shard(store: ObjectStore, shard: int) -> bytes:
    _, manifest = read_current(store)
    if manifest is None:
        raise SnapshotError("no published snapshot")
    ref = manifest["repo_shards"]["objects"].get(str(shard))
    if ref is None:
        raise SnapshotError(f"shard {shard} not in the current snapshot")
    return read_object(store, ref)

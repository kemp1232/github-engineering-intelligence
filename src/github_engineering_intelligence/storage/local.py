"""Filesystem object store used for local development and tests.

Layout under ``root``: objects at ``<root>/<key>``, sidecar metadata at
``<root>/.meta/<key>.json``, temporary files in ``<root>/.tmp``. The etag is the sha256 of the
content. Every mutation runs under an exclusive ``fcntl.flock`` on ``<root>/.lock`` so
conditional writes are atomic across threads and processes.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import tempfile
import threading
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path

from github_engineering_intelligence.storage.base import (
    CHUNK_SIZE,
    ObjectInfo,
    ObjectNotFoundError,
    PreconditionFailedError,
    sha256_path,
)
from github_engineering_intelligence.storage.keys import validate_key, validate_prefix

_RESERVED = (".meta", ".tmp", ".lock")


class LocalObjectStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / ".meta").mkdir(exist_ok=True)
        (self.root / ".tmp").mkdir(exist_ok=True)
        self._lock_path = self.root / ".lock"
        self._thread_lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _object_path(self, key: str) -> Path:
        return self.root / validate_key(key)

    def _meta_path(self, key: str) -> Path:
        return self.root / ".meta" / f"{validate_key(key)}.json"

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        with self._thread_lock, self._lock_path.open("a+") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _stage(self, data: bytes | Path) -> tuple[Path, str, int]:
        """Copy data into a temp file inside the store, returning (path, sha256, size)."""
        fd, temp_name = tempfile.mkstemp(dir=self.root / ".tmp", prefix="obj-")
        temp = Path(temp_name)
        digest = hashlib.sha256()
        size = 0
        try:
            with os.fdopen(fd, "wb") as out:
                if isinstance(data, bytes | bytearray | memoryview):
                    payload = bytes(data)
                    out.write(payload)
                    digest.update(payload)
                    size = len(payload)
                else:
                    with Path(data).open("rb") as source:
                        while chunk := source.read(CHUNK_SIZE):
                            out.write(chunk)
                            digest.update(chunk)
                            size += len(chunk)
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        return temp, digest.hexdigest(), size

    def _write(
        self,
        key: str,
        data: bytes | Path,
        content_type: str,
        metadata: Mapping[str, str] | None,
    ) -> ObjectInfo:
        target = self._object_path(key)
        meta_path = self._meta_path(key)
        temp, sha, size = self._stage(data)
        meta_temp = None
        try:
            now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
            record = {
                "sha256": sha,
                "size": size,
                "content_type": content_type,
                "metadata": dict(metadata or {}),
                "last_modified": now.isoformat(),
            }
            fd, meta_name = tempfile.mkstemp(dir=self.root / ".tmp", prefix="meta-")
            meta_temp = Path(meta_name)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(record, out, sort_keys=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            meta_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp, target)
            os.replace(meta_temp, meta_path)
        finally:
            temp.unlink(missing_ok=True)
            if meta_temp is not None:
                meta_temp.unlink(missing_ok=True)
        return ObjectInfo(
            key=key,
            size=size,
            etag=sha,
            sha256=sha,
            last_modified=now,
            metadata=dict(metadata or {}),
        )

    def _head_unlocked(self, key: str) -> ObjectInfo | None:
        path = self._object_path(key)
        if not path.is_file():
            return None
        size = path.stat().st_size
        record: dict = {}
        meta_path = self._meta_path(key)
        if meta_path.is_file():
            record = json.loads(meta_path.read_text(encoding="utf-8"))
        if record.get("size") != size or not record.get("sha256"):
            # Sidecar missing or stale (e.g. interrupted write): trust the bytes.
            record = {
                "sha256": sha256_path(path),
                "metadata": record.get("metadata", {}),
                "last_modified": datetime.fromtimestamp(path.stat().st_mtime, UTC)
                .replace(tzinfo=None, microsecond=0)
                .isoformat(),
            }
        return ObjectInfo(
            key=key,
            size=size,
            etag=record["sha256"],
            sha256=record["sha256"],
            last_modified=datetime.fromisoformat(record["last_modified"]),
            metadata=dict(record.get("metadata") or {}),
        )

    # ------------------------------------------------------------------ API
    def put(self, key, data, *, content_type="application/octet-stream", metadata=None):
        validate_key(key)
        with self._locked():
            return self._write(key, data, content_type, metadata)

    def put_if_absent(self, key, data, *, content_type="application/octet-stream", metadata=None):
        validate_key(key)
        with self._locked():
            if self._object_path(key).exists():
                raise PreconditionFailedError(f"object already exists: {key}")
            return self._write(key, data, content_type, metadata)

    def put_if_match(
        self, key, data, etag, *, content_type="application/octet-stream", metadata=None
    ):
        validate_key(key)
        with self._locked():
            current = self._head_unlocked(key)
            if current is None or current.etag != etag.strip('"'):
                raise PreconditionFailedError(f"etag mismatch for {key}")
            return self._write(key, data, content_type, metadata)

    def get(self, key: str) -> bytes:
        path = self._object_path(key)
        try:
            return path.read_bytes()
        except FileNotFoundError as error:
            raise ObjectNotFoundError(key) from error

    def get_to_file(self, key: str, path: Path) -> ObjectInfo:
        info = self.head(key)
        if info is None:
            raise ObjectNotFoundError(key)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self._object_path(key), path)
        return info

    def head(self, key: str) -> ObjectInfo | None:
        validate_key(key)
        return self._head_unlocked(key)

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        validate_prefix(prefix)
        keys = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            rel_dir = Path(dirpath).relative_to(self.root)
            if rel_dir == Path("."):
                dirnames[:] = [d for d in dirnames if d not in _RESERVED]
                filenames = [f for f in filenames if f not in _RESERVED]
            for name in filenames:
                key = (rel_dir / name).as_posix() if rel_dir != Path(".") else name
                if key.startswith(prefix):
                    keys.append(key)
        for key in sorted(keys):
            info = self._head_unlocked(key)
            if info is not None:
                yield info

    def delete(self, key: str) -> None:
        validate_key(key)
        with self._locked():
            self._object_path(key).unlink(missing_ok=True)
            self._meta_path(key).unlink(missing_ok=True)

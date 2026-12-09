"""Pipeline lease lock stored in metadata (in addition to GitHub Actions concurrency)."""

from __future__ import annotations

import contextlib
import os
import socket
import sys
import threading
import uuid
from collections.abc import Iterator
from datetime import timedelta

from github_engineering_intelligence.metadata.store import MetadataStore

PIPELINE_LOCK = "pipeline"


class LockNotAcquired(RuntimeError):
    pass


class LockLost(RuntimeError):
    pass


def default_owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


class LockHandle:
    def __init__(self, meta: MetadataStore, name: str, owner: str, ttl: timedelta) -> None:
        self.meta = meta
        self.name = name
        self.owner = owner
        self.ttl = ttl

    def renew(self) -> None:
        if not self.meta.renew_lock(self.name, self.owner, self.ttl):
            raise LockLost(f"lock {self.name!r} is no longer held by {self.owner}")


class LockHeartbeat:
    """Renews a lease from a daemon thread every ``interval`` seconds until the block exits.

    For commands whose steps can outlive the lease (manual backfill, silver, gold). A renewal
    that finds the lease taken records it; ``check`` then raises ``LockLost``. A metadata error
    during a renewal is reported and retried on the next beat.
    """

    def __init__(self, handle: LockHandle, interval: float) -> None:
        if interval <= 0:
            raise ValueError("heartbeat interval must be > 0")
        self.handle = handle
        self.interval = interval
        self.renewals = 0
        self.lost: str | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._beat, name="gei-lock-heartbeat", daemon=True)

    def __enter__(self) -> LockHeartbeat:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()

    def _beat(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.handle.renew()
            except LockLost as error:
                self.lost = str(error)
                return
            except Exception as error:  # transient metadata failure: try again next beat
                print(f"lock renewal failed, retrying: {error}", file=sys.stderr)
            else:
                self.renewals += 1

    def check(self) -> None:
        if self.lost is not None:
            raise LockLost(self.lost)


@contextlib.contextmanager
def pipeline_lock(
    meta: MetadataStore, owner: str, ttl: timedelta, *, name: str = PIPELINE_LOCK
) -> Iterator[LockHandle]:
    if not meta.acquire_lock(name, owner, ttl):
        raise LockNotAcquired(f"lock {name!r} is held by another run")
    try:
        yield LockHandle(meta, name, owner, ttl)
    finally:
        meta.release_lock(name, owner)

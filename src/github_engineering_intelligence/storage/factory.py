"""Build the configured object store."""

from __future__ import annotations

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.storage.base import ObjectStore


def make_store(settings: Settings) -> ObjectStore:
    if settings.store_backend == "local":
        from github_engineering_intelligence.storage.local import LocalObjectStore

        return LocalObjectStore(settings.local_root)
    if settings.store_backend == "r2":
        from github_engineering_intelligence.storage.r2 import R2ObjectStore

        return R2ObjectStore.from_settings(settings)
    raise ValueError(f"unknown store backend {settings.store_backend!r}")

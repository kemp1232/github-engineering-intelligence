from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from github_engineering_intelligence.config import Settings, load_settings
from github_engineering_intelligence.metadata.executor import SqliteExecutor
from github_engineering_intelligence.metadata.migrations import apply_migrations
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.storage.local import LocalObjectStore

REPO_ROOT = Path(__file__).resolve().parents[1]


class Clock:
    """Controllable UTC clock for metadata state transitions."""

    def __init__(self, start: datetime = datetime(2026, 11, 3, 12, 0, 0)) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture(autouse=True)
def _no_failpoint(monkeypatch):
    monkeypatch.delenv("GEI_FAIL_AT", raising=False)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return load_settings(
        {
            "GEI_LOCAL_ROOT": str(tmp_path / "store"),
            "GEI_SQLITE_PATH": str(tmp_path / "metadata.db"),
            "GEI_DUCKDB_TEMP_DIR": str(tmp_path / "duck_tmp"),
            "GEI_WORK_DIR": str(tmp_path / "work"),
            "GEI_DUCKDB_MEMORY_LIMIT": "1GB",
            "GEI_BUDGETS_PATH": str(REPO_ROOT / "config" / "budgets.yml"),
        }
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def executor(settings) -> SqliteExecutor:
    ex = SqliteExecutor(settings.sqlite_path)
    apply_migrations(ex)
    yield ex
    ex.close()


@pytest.fixture
def meta(executor, clock) -> MetadataStore:
    return MetadataStore(executor, clock)


@pytest.fixture
def store(settings) -> LocalObjectStore:
    return LocalObjectStore(settings.local_root)


@pytest.fixture
def make_env(tmp_path, clock):
    """Factory for isolated Bronze+Silver environments (own store, metadata, source dir)."""
    from helpers.silver_env import SilverEnv

    executors = []

    def factory(name: str) -> SilverEnv:
        root = tmp_path / name
        env_settings = load_settings(
            {
                "GEI_LOCAL_ROOT": str(root / "store"),
                "GEI_SQLITE_PATH": str(root / "metadata.db"),
                "GEI_DUCKDB_TEMP_DIR": str(root / "duck_tmp"),
                "GEI_WORK_DIR": str(root / "work"),
                "GEI_DUCKDB_MEMORY_LIMIT": "1GB",
            }
        )
        ex = SqliteExecutor(env_settings.sqlite_path)
        apply_migrations(ex)
        executors.append(ex)
        return SilverEnv(
            env_settings,
            LocalObjectStore(env_settings.local_root),
            MetadataStore(ex, clock),
            root / "source",
        )

    yield factory
    for ex in executors:
        ex.close()


@pytest.fixture
def env(make_env):
    return make_env("main")

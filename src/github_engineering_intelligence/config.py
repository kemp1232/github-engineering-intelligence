"""Runtime settings loaded from environment variables (see .env.example)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml

from github_engineering_intelligence.timeutil import parse_iso_z

StoreBackend = Literal["local", "r2"]
MetadataBackend = Literal["sqlite", "d1"]


@dataclass(frozen=True)
class Settings:
    store_backend: StoreBackend = "local"
    local_root: Path = Path(".local/store")
    metadata_backend: MetadataBackend = "sqlite"
    sqlite_path: Path = Path(".local/metadata.db")
    r2_account_id: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: str | None = None
    r2_bucket: str | None = None
    cf_account_id: str | None = None
    d1_database_id: str | None = None
    cf_api_token: str | None = None
    duckdb_memory_limit: str = "4GB"
    duckdb_threads: int = 2
    duckdb_temp_dir: Path = Path(".local/duckdb_tmp")
    duckdb_max_temp_size: str = "20GB"
    work_dir: Path = Path(".local/work")
    budgets_path: Path = Path("config/budgets.yml")
    analytics_path: Path = Path("config/analytics.yml")
    technology_rules_path: Path = Path("config/technology_rules.yml")
    fixed_now: datetime | None = None

    def __repr__(self) -> str:  # never print secrets
        return (
            f"Settings(store_backend={self.store_backend!r}, "
            f"metadata_backend={self.metadata_backend!r}, local_root={str(self.local_root)!r})"
        )


def _choice(value: str, allowed: tuple[str, ...], name: str) -> str:
    if value not in allowed:
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}")
    return value


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env

    def get(name: str) -> str | None:
        value = env.get(name)
        return value if value not in (None, "") else None

    def path(name: str, default: str) -> Path:
        return Path(get(name) or default)

    fixed_now = get("GEI_FIXED_NOW")
    threads = int(get("GEI_DUCKDB_THREADS") or 2)
    if threads < 1:
        raise ValueError("GEI_DUCKDB_THREADS must be >= 1")

    return Settings(
        store_backend=_choice(  # type: ignore[arg-type]
            get("GEI_STORE_BACKEND") or "local", ("local", "r2"), "GEI_STORE_BACKEND"
        ),
        local_root=path("GEI_LOCAL_ROOT", ".local/store"),
        metadata_backend=_choice(  # type: ignore[arg-type]
            get("GEI_METADATA_BACKEND") or "sqlite", ("sqlite", "d1"), "GEI_METADATA_BACKEND"
        ),
        sqlite_path=path("GEI_SQLITE_PATH", ".local/metadata.db"),
        r2_account_id=get("R2_ACCOUNT_ID"),
        r2_access_key_id=get("R2_ACCESS_KEY_ID"),
        r2_secret_access_key=get("R2_SECRET_ACCESS_KEY"),
        r2_bucket=get("R2_BUCKET"),
        cf_account_id=get("CLOUDFLARE_ACCOUNT_ID"),
        d1_database_id=get("D1_DATABASE_ID"),
        cf_api_token=get("CLOUDFLARE_API_TOKEN"),
        duckdb_memory_limit=get("GEI_DUCKDB_MEMORY_LIMIT") or "4GB",
        duckdb_threads=threads,
        duckdb_temp_dir=path("GEI_DUCKDB_TEMP_DIR", ".local/duckdb_tmp"),
        duckdb_max_temp_size=get("GEI_DUCKDB_MAX_TEMP_SIZE") or "20GB",
        work_dir=path("GEI_WORK_DIR", ".local/work"),
        budgets_path=path("GEI_BUDGETS_PATH", "config/budgets.yml"),
        analytics_path=path("GEI_ANALYTICS_PATH", "config/analytics.yml"),
        technology_rules_path=path("GEI_TECHNOLOGY_RULES_PATH", "config/technology_rules.yml"),
        fixed_now=parse_iso_z(fixed_now) if fixed_now else None,
    )


def load_yaml(path: Path) -> dict:
    with Path(path).open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    return data

"""Build the configured metadata executor and store."""

from __future__ import annotations

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.metadata.executor import (
    D1HttpExecutor,
    SqlExecutor,
    SqliteExecutor,
)
from github_engineering_intelligence.metadata.store import MetadataStore


def make_executor(settings: Settings) -> SqlExecutor:
    if settings.metadata_backend == "sqlite":
        return SqliteExecutor(settings.sqlite_path)
    if settings.metadata_backend == "d1":
        missing = [
            name
            for name, value in (
                ("CLOUDFLARE_ACCOUNT_ID", settings.cf_account_id),
                ("D1_DATABASE_ID", settings.d1_database_id),
                ("CLOUDFLARE_API_TOKEN", settings.cf_api_token),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"D1 metadata requires: {', '.join(missing)}")
        return D1HttpExecutor(
            settings.cf_account_id,  # type: ignore[arg-type]
            settings.d1_database_id,  # type: ignore[arg-type]
            settings.cf_api_token,  # type: ignore[arg-type]
        )
    raise ValueError(f"unknown metadata backend {settings.metadata_backend!r}")


def make_metadata(settings: Settings) -> MetadataStore:
    return MetadataStore(make_executor(settings))

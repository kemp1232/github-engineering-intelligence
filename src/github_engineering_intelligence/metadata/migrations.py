"""Migration runner for local SQLite using the same files wrangler applies to D1.

The bookkeeping table matches wrangler's D1 migrations table (configured with
``migrations_table = "schema_migrations"``), so both runners agree on what is applied.
"""

from __future__ import annotations

import re
from pathlib import Path

from github_engineering_intelligence.metadata.executor import SqlExecutor, SqliteExecutor

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations" / "d1"
MIGRATION_NAME_RE = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")

SCHEMA_MIGRATIONS_DDL = (
    "CREATE TABLE IF NOT EXISTS schema_migrations ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "name TEXT UNIQUE, "
    "applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)"
)


class SchemaOutOfDateError(RuntimeError):
    pass


def list_migrations(directory: Path = MIGRATIONS_DIR) -> list[str]:
    names = sorted(p.name for p in Path(directory).glob("*.sql"))
    invalid = [name for name in names if not MIGRATION_NAME_RE.match(name)]
    if invalid:
        raise ValueError(f"invalid migration file names: {invalid}")
    return names


def _applied(executor: SqlExecutor) -> set[str]:
    rows = executor.query(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    )
    if not rows:
        return set()
    return {row["name"] for row in executor.query("SELECT name FROM schema_migrations")}


def pending_migrations(executor: SqlExecutor, directory: Path = MIGRATIONS_DIR) -> list[str]:
    applied = _applied(executor)
    return [name for name in list_migrations(directory) if name not in applied]


def apply_migrations(executor: SqliteExecutor, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations in order; each file plus its bookkeeping row is atomic."""
    executor.execute(SCHEMA_MIGRATIONS_DDL)
    applied = []
    for name in pending_migrations(executor, directory):
        script = (Path(directory) / name).read_text(encoding="utf-8")
        # Name is validated by MIGRATION_NAME_RE, so it is safe to inline.
        executor.executescript(f"{script}\nINSERT INTO schema_migrations (name) VALUES ('{name}');")
        applied.append(name)
    return applied


def assert_schema_current(executor: SqlExecutor, directory: Path = MIGRATIONS_DIR) -> None:
    pending = pending_migrations(executor, directory)
    if pending:
        raise SchemaOutOfDateError(
            f"metadata schema has pending migrations {pending}; run `gei db migrate` "
            "(SQLite) or `wrangler d1 migrations apply` (D1)"
        )

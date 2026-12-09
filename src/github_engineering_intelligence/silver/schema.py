"""Silver event schema (plan section 3.4).

The first 26 columns are the legacy canonical columns (transformations/flatten.py at
70c251c). ``archive_hour`` and ``source_line`` were added so deduplication order is
reproducible without the bronze archive.
"""

from __future__ import annotations

SILVER_SCHEMA_VERSION = 1

SILVER_COLUMNS: list[tuple[str, str]] = [
    ("event_id", "VARCHAR"),
    ("event_type", "VARCHAR"),
    ("event_at", "TIMESTAMP"),
    ("is_public", "BOOLEAN"),
    ("actor_id", "BIGINT"),
    ("actor_login", "VARCHAR"),
    ("repo_id", "BIGINT"),
    ("repo_name", "VARCHAR"),
    ("org_id", "BIGINT"),
    ("org_login", "VARCHAR"),
    ("action", "VARCHAR"),
    ("issue_id", "BIGINT"),
    ("issue_number", "BIGINT"),
    ("issue_state", "VARCHAR"),
    ("issue_created_at", "TIMESTAMP"),
    ("issue_closed_at", "TIMESTAMP"),
    ("pr_id", "BIGINT"),
    ("pr_number", "BIGINT"),
    ("pr_state", "VARCHAR"),
    ("pr_merged", "BOOLEAN"),
    ("pr_created_at", "TIMESTAMP"),
    ("pr_closed_at", "TIMESTAMP"),
    ("pr_merged_at", "TIMESTAMP"),
    ("source_file", "VARCHAR"),
    ("event_date", "DATE"),
    ("event_hour", "INTEGER"),
    ("archive_hour", "TIMESTAMP"),
    ("source_line", "BIGINT"),
]

NOT_NULL_COLUMNS = ("event_id", "source_file", "archive_hour", "source_line")

LEGACY_COLUMNS: list[str] = [name for name, _ in SILVER_COLUMNS[:26]]

QUARANTINE_EXTRA: list[tuple[str, str]] = [
    ("corrupt_record", "VARCHAR"),
    ("rejection_reason", "VARCHAR"),
]

# First-match order of the legacy quality rules (transformations/quality.py:16-63).
REJECTION_REASONS: tuple[str, ...] = (
    "malformed_json",
    "missing_event_id",
    "missing_event_type",
    "invalid_event_timestamp",
    "missing_repo_id",
    "missing_repo_name",
    "missing_actor_id",
)

COLUMN_NAMES: list[str] = [name for name, _ in SILVER_COLUMNS]


def column_list(prefix: str = "") -> str:
    return ", ".join(f"{prefix}{name}" for name in COLUMN_NAMES)


def silver_table_ddl(table: str, *, quarantine_columns: bool = False) -> str:
    columns = list(SILVER_COLUMNS)
    if quarantine_columns:
        columns += QUARANTINE_EXTRA
    body = ", ".join(f"{name} {dtype}" for name, dtype in columns)
    return f"CREATE TABLE IF NOT EXISTS {table} ({body})"

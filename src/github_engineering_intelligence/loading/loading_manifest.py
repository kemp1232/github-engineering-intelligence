
import sqlite3

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from github_engineering_intelligence.loading.partition_scanner import (
    scan_partitions,
)

from github_engineering_intelligence.loading.config import (
    MANIFEST_PATH,
)

SCHEMA_VERSION = 1


def get_connection():
    MANIFEST_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    return sqlite3.connect(MANIFEST_PATH)


def initialize_manifest():
    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS loading_manifest (
                    event_date TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL,
                    file_count INTEGER NOT NULL,
                    file_size_bytes INTEGER NOT NULL,
                    row_count INTEGER NOT NULL,
                    schema_version INTEGER NOT NULL,
                    loaded_at TEXT NOT NULL,

                    CHECK (file_count > 0),
                    CHECK (file_size_bytes >= 0),
                    CHECK (row_count >= 0)
                )
            """)


def get_loaded_partitions() -> dict:
    with closing(get_connection()) as conn:
        rows = conn.execute("""
            SELECT
                event_date,
                content_hash,
                file_count,
                file_size_bytes,
                row_count,
                schema_version,
                loaded_at
            FROM loading_manifest
            ORDER BY event_date
        """).fetchall()

    return {
        row[0]: {
            "content_hash": row[1],
            "file_count": row[2],
            "file_size_bytes": row[3],
            "row_count": row[4],
            "schema_version": row[5],
            "loaded_at": row[6],
        }
        for row in rows
    }


def detect_changes(
    current: dict,
    loaded: dict,
) -> dict:
    current_dates = set(current)
    loaded_dates = set(loaded)

    new = sorted(current_dates - loaded_dates)
    removed = sorted(loaded_dates - current_dates)

    modified = []
    unchanged = []

    for event_date in sorted(
        current_dates & loaded_dates
    ):
        content_changed = (
            current[event_date]["content_hash"]
            != loaded[event_date]["content_hash"]
        )

        schema_changed = (
            loaded[event_date]["schema_version"]
            != SCHEMA_VERSION
        )

        if content_changed or schema_changed:
            modified.append(event_date)
        else:
            unchanged.append(event_date)

    return {
        "new": new,
        "modified": modified,
        "removed": removed,
        "unchanged": unchanged,
    }


def save_checkpoint(
    event_date: str,
    metadata: dict,
    row_count: int,
):
    loaded_at = datetime.now(
        timezone.utc
    ).isoformat()

    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                INSERT INTO loading_manifest (
                    event_date,
                    content_hash,
                    file_count,
                    file_size_bytes,
                    row_count,
                    schema_version,
                    loaded_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(event_date)
                DO UPDATE SET
                    content_hash = excluded.content_hash,
                    file_count = excluded.file_count,
                    file_size_bytes = excluded.file_size_bytes,
                    row_count = excluded.row_count,
                    schema_version = excluded.schema_version,
                    loaded_at = excluded.loaded_at
            """, (
                event_date,
                metadata["content_hash"],
                metadata["file_count"],
                metadata["file_size_bytes"],
                row_count,
                SCHEMA_VERSION,
                loaded_at,
            ))


def remove_checkpoint(event_date: str):
    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                DELETE FROM loading_manifest
                WHERE event_date = ?
            """, (event_date,))


def main():
    initialize_manifest()

    current = scan_partitions()
    loaded = get_loaded_partitions()

    changes = detect_changes(current, loaded)

    print("\nLoading manifest")
    print("----------------")

    print(f"Available partitions: {len(current)}")
    print(f"Loaded partitions: {len(loaded)}")

    for status, partitions in changes.items():
        print(
            f"\n{status.capitalize()}: "
            f"{len(partitions)}"
        )

        for event_date in partitions:
            print(f"  {event_date}")

    total_records = sum(
        metadata["row_count"]
        for metadata in loaded.values()
    )

    print("\nCheckpointed records:")
    print(f"  {total_records:,}")


if __name__ == "__main__":
    main()

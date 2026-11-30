
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from contextlib import closing
from pathlib import Path


MANIFEST_PATH = Path("data/metadata/transformation.db")
BRONZE_DIR = Path("data/bronze")
SCHEMA_VERSION = 1


def get_connection() -> sqlite3.Connection:
    MANIFEST_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    return sqlite3.connect(MANIFEST_PATH)


def initialize_manifest() -> None:
    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                transformation_manifest (
                    archive_name TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL,
                    file_size_bytes INTEGER NOT NULL,
                    event_dates TEXT NOT NULL,
                    processed_at TEXT NOT NULL,
                    schema_version INTEGER NOT NULL
                )
            """)


def calculate_file_hash(path: Path) -> str:
    sha256 = hashlib.sha256()

    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            sha256.update(chunk)

    return sha256.hexdigest()


def scan_archives() -> dict:
    archives = {}

    for path in sorted(BRONZE_DIR.glob("*.json.gz")):
        archives[path.name] = {
            "content_hash": calculate_file_hash(path),
            "file_size_bytes": path.stat().st_size,
        }

    return archives


def get_processed_archives() -> dict:
    with closing(get_connection()) as conn:
        rows = conn.execute("""
            SELECT
                archive_name,
                content_hash,
                file_size_bytes,
                event_dates,
                schema_version
            FROM transformation_manifest
        """).fetchall()

    return {
        row[0]: {
            "content_hash": row[1],
            "file_size_bytes": row[2],
            "event_dates": json.loads(row[3]),
            "schema_version": row[4],
        }
        for row in rows
    }


def detect_changes(
    current: dict,
    processed: dict,
) -> dict:

    new = sorted(current.keys() - processed.keys())

    removed = sorted(processed.keys() - current.keys())

    modified = []
    unchanged = []

    for name in sorted(
        current.keys() & processed.keys()
    ):
        if (
            current[name]["content_hash"]
            != processed[name]["content_hash"]
            or processed[name]["schema_version"]
            != SCHEMA_VERSION
        ):
            modified.append(name)
        else:
            unchanged.append(name)

    return {
        "new": new,
        "modified": modified,
        "removed": removed,
        "unchanged": unchanged,
    }


def save_checkpoint(
    archives: dict,
    archive_event_dates: dict,
) -> None:
    processed_at = datetime.now(timezone.utc).isoformat()

    records = [
        (
            name,
            metadata["content_hash"],
            metadata["file_size_bytes"],
            json.dumps(
                sorted(archive_event_dates[name])
            ),
            processed_at,
            SCHEMA_VERSION,
        )
        for name, metadata in archives.items()
    ]

    with closing(get_connection()) as conn:
        with conn:
            conn.execute("""
                DELETE FROM transformation_manifest
            """)

            conn.executemany("""
                INSERT INTO transformation_manifest (
                    archive_name,
                    content_hash,
                    file_size_bytes,
                    event_dates,
                    processed_at,
                    schema_version
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, records)


def main():
    initialize_manifest()

    current = scan_archives()
    processed = get_processed_archives()

    changes = detect_changes(current, processed)

    print("\nTransformation manifest")
    print("-------------------------")
    print(f"Available archives: {len(current)}")
    print(f"Processed archives: {len(processed)}")

    for status, archives in changes.items():
        print(f"\n{status.capitalize()}: {len(archives)}")

        for name in archives:
            print(f"  {name}")


if __name__ == "__main__":
    main()



import subprocess

from pathlib import Path

from github_engineering_intelligence.loading.clickhouse_client import (
    create_client,
)

from github_engineering_intelligence.loading.partition_scanner import (
    scan_partitions,
)

from github_engineering_intelligence.loading import (
    loading_manifest as manifest,
)


VERIFY_SQL_PATH = Path(
    "sql/clickhouse/003_verify_initial_load.sql"
)


def verify_existing_data() -> dict:
    if not VERIFY_SQL_PATH.is_file():
        raise RuntimeError(
            "Reconciliation SQL file not found"
        )

    command = [
        "docker",
        "compose",
        "exec",
        "-T",
        "clickhouse",
        "sh",
        "-c",
        (
            'clickhouse-client '
            '--user "$CLICKHOUSE_USER" '
            '--password "$CLICKHOUSE_PASSWORD" '
            '--database "$CLICKHOUSE_DB" '
            '--format TabSeparated '
            '--multiquery'
        ),
    ]

    result = subprocess.run(
        command,
        input=VERIFY_SQL_PATH.read_text(),
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    lines = [
        line.split("\t")
        for line in result.stdout.splitlines()
        if line.strip()
    ]

    if len(lines) < 6:
        raise RuntimeError(
            "Unexpected reconciliation output"
        )

    silver_count, target_count, counts_match = (
        map(int, lines[0])
    )

    missing_events = int(lines[1][0])
    unexpected_events = int(lines[2][0])
    duplicate_events = int(lines[3][0])

    compared_events, mismatched_events = (
        map(int, lines[4])
    )

    if (
        silver_count != target_count
        or counts_match != 1
        or missing_events != 0
        or unexpected_events != 0
        or duplicate_events != 0
        or compared_events != silver_count
        or mismatched_events != 0
    ):
        raise RuntimeError(
            "Existing data reconciliation failed"
        )

    partition_counts = {}

    for row in lines[5:]:
        event_date, silver_rows, target_rows, match = row

        if (
            int(silver_rows) != int(target_rows)
            or int(match) != 1
        ):
            raise RuntimeError(
                f"Partition mismatch: {event_date}"
            )

        partition_counts[event_date] = int(target_rows)

    if sum(partition_counts.values()) != target_count:
        raise RuntimeError(
            "Partition totals do not match"
        )

    print("Full data reconciliation: PASSED")
    print(f"Verified events: {target_count:,}")

    return partition_counts


def main():
    manifest.initialize_manifest()

    if manifest.get_loaded_partitions():
        raise RuntimeError(
            "Bootstrap requires an empty loading manifest"
        )

    current = scan_partitions()

    print("\nCheckpoint bootstrap")
    print("--------------------")

    print(
        f"Silver partitions: {len(current)}"
    )

    client = create_client()

    try:
        staging_count = int(
            client.command(
                "SELECT count() "
                "FROM github_events_staging"
            )
        )

        if staging_count != 0:
            raise RuntimeError(
                "Staging table must be empty"
            )

        partition_counts = verify_existing_data()

        if set(current) != set(partition_counts):
            raise RuntimeError(
                "Silver and ClickHouse partition "
                "dates do not match"
            )

        if scan_partitions() != current:
            raise RuntimeError(
                "Silver changed during reconciliation"
            )

        # Commit all bootstrap checkpoints together.
        # No partially initialized manifest.
        from contextlib import closing
        from datetime import datetime, timezone

        loaded_at = datetime.now(
            timezone.utc
        ).isoformat()

        records = [
            (
                event_date,
                metadata["content_hash"],
                metadata["file_count"],
                metadata["file_size_bytes"],
                partition_counts[event_date],
                manifest.SCHEMA_VERSION,
                loaded_at,
            )
            for event_date, metadata in current.items()
        ]

        with closing(manifest.get_connection()) as conn:
            with conn:
                conn.executemany("""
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
                """, records)

        for event_date, count in partition_counts.items():
            print(
                f"Checkpoint saved: "
                f"{event_date} ({count:,} events)"
            )

        print("\nBootstrap completed successfully.")

        print(
            f"Checkpointed partitions: "
            f"{len(partition_counts)}"
        )

        print(
            f"Checkpointed events: "
            f"{sum(partition_counts.values()):,}"
        )

    finally:
        client.close()


if __name__ == "__main__":
    main()

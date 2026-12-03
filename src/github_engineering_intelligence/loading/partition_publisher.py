
from clickhouse_connect.driver.client import Client

from github_engineering_intelligence.loading.clickhouse_client import (
    create_client,
)

from github_engineering_intelligence.loading import (
    loading_manifest as manifest,
)

from github_engineering_intelligence.loading.partition_scanner import (
    scan_partitions,
)

from github_engineering_intelligence.loading.partition_loader import (
    TARGET_TABLE,
    STAGING_TABLE,
    EVENT_COLUMNS,
    validate_partition_date,
    clear_staging,
    stage_partition,
    validate_staging,
    verify_cross_partition_duplicates,
)
import os

def replace_partition(
    client: Client,
    event_date: str,
):
    validate_partition_date(event_date)

    client.command(f"""
        ALTER TABLE {TARGET_TABLE}
        REPLACE PARTITION '{event_date}'
        FROM {STAGING_TABLE}
    """)

    print(f"Partition published: {event_date}")


def verify_published_partition(
    client: Client,
    event_date: str,
    expected_count: int,
):
    validate_partition_date(event_date)

    target_count, target_unique = client.query(f"""
        SELECT
            count(),
            uniqExact(event_id)
        FROM {TARGET_TABLE}
        WHERE event_date = toDate('{event_date}')
    """).first_row

    if target_count != expected_count:
        raise RuntimeError(
            "Published partition count mismatch"
        )

    if target_count != target_unique:
        raise RuntimeError(
            "Published partition contains duplicates"
        )

    comparisons = " OR ".join(
        f"NOT isNotDistinctFrom("
        f"staging.{column}, target.{column})"
        for column in EVENT_COLUMNS
        if column != "event_id"
    )

    compared, mismatched = client.query(f"""
        SELECT
            count(),
            countIf({comparisons})
        FROM {STAGING_TABLE} AS staging
        INNER JOIN
        (
            SELECT *
            FROM {TARGET_TABLE}
            WHERE event_date = toDate('{event_date}')
        ) AS target
            ON staging.event_id = target.event_id
    """).first_row

    if (
        compared != expected_count
        or mismatched != 0
    ):
        raise RuntimeError(
            "Published partition reconciliation failed"
        )

    print("Published record count: PASSED")
    print("Published event uniqueness: PASSED")
    print("Published column reconciliation: PASSED")

    return target_count


def publish_partition(
    client: Client,
    event_date: str,
    expected_metadata: dict,
    expected_count: int,
):
    validate_partition_date(event_date)

    if expected_count <= 0:
        raise RuntimeError(
            "Cannot publish an empty partition"
        )

    current = scan_partitions()

    if current.get(event_date) != expected_metadata:
        raise RuntimeError(
            "Silver changed before publication"
        )

    verified_count = validate_staging(
        client,
        event_date,
    )

    if verified_count != expected_count:
        raise RuntimeError(
            "Unexpected staging record count"
        )

    verify_cross_partition_duplicates(
        client,
        event_date,
    )

    if scan_partitions() != current:
        raise RuntimeError(
            "Silver changed during validation"
        )

    if os.getenv("SIMULATE_LOADING_FAILURE_BEFORE_PUBLISH") == "1":
        raise RuntimeError(
            "Simulated failure before ClickHouse publication"
        )

    replace_partition(
        client,
        event_date,
    )

    published_count = verify_published_partition(
        client,
        event_date,
        expected_count,
    )

    if scan_partitions() != current:
        raise RuntimeError(
            "Silver changed during publication"
        )

    if os.getenv("SIMULATE_LOADING_FAILURE_BEFORE_CHECKPOINT") == "1":
        raise RuntimeError(
            "Simulated failure before loading checkpoint"
        )

    if os.getenv("SIMULATE_LOADING_CRASH") == "1":
        print(
            "Simulating abrupt loading process termination...",
            flush=True,
        )

        os._exit(99)

    manifest.save_checkpoint(
        event_date,
        expected_metadata,
        published_count,
    )

    print(f"Checkpoint saved: {event_date}")
    print(
        f"Published events: {published_count:,}"
    )

    return published_count


def main():
    event_date = "2026-11-02"

    manifest.initialize_manifest()

    current = scan_partitions()

    if event_date not in current:
        raise RuntimeError(
            "Requested Silver partition not found"
        )

    client = create_client()

    try:
        print("\nPartition publication verification")
        print("----------------------------------")

        print(f"Partition: {event_date}")

        clear_staging(client)

        stage_partition(
            client,
            event_date,
        )

        row_count = int(client.command(f"""
            SELECT count()
            FROM {STAGING_TABLE}
        """))

        publish_partition(
            client,
            event_date,
            current[event_date],
            row_count,
        )

        print("\nPartition publication: PASSED")

    finally:
        try:
            clear_staging(client)
            print("Staging table cleared.")
        finally:
            client.close()


if __name__ == "__main__":
    main()

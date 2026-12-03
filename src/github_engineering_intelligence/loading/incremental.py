
import time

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
    clear_staging,
    stage_partition,
)

from github_engineering_intelligence.loading.partition_publisher import (
    publish_partition,
)


def get_target_partition_counts(
    client: Client,
) -> dict:
    result = client.query(f"""
        SELECT
            event_date,
            count()
        FROM {TARGET_TABLE}
        GROUP BY event_date
        ORDER BY event_date
    """)

    return {
        str(event_date): count
        for event_date, count in result.result_rows
    }


def verify_final_state(
    client: Client,
    expected_partitions: dict,
):
    current = scan_partitions()

    if current != expected_partitions:
        raise RuntimeError(
            "Silver changed during synchronization"
        )

    loaded = manifest.get_loaded_partitions()

    changes = manifest.detect_changes(
        current,
        loaded,
    )

    if (
        changes["new"]
        or changes["modified"]
        or changes["removed"]
    ):
        raise RuntimeError(
            "Loading manifest is not synchronized"
        )

    target_counts = get_target_partition_counts(
        client
    )

    expected_counts = {
        event_date: metadata["row_count"]
        for event_date, metadata in loaded.items()
    }

    if target_counts != expected_counts:
        raise RuntimeError(
            "Target and checkpoint counts differ"
        )

    total, unique = client.query(f"""
        SELECT
            count(),
            uniqExact(event_id)
        FROM {TARGET_TABLE}
    """).first_row

    if total != unique:
        raise RuntimeError(
            "Target contains duplicate event IDs"
        )

    staging_count = int(client.command(f"""
        SELECT count()
        FROM {STAGING_TABLE}
    """))

    if staging_count != 0:
        raise RuntimeError(
            "Staging table is not empty"
        )

    print("\nFinal synchronization verification")
    print("----------------------------------")
    print("Manifest consistency: PASSED")
    print("Partition counts: PASSED")
    print("Global event uniqueness: PASSED")
    print("Staging cleanup: PASSED")

    print(f"Total partitions: {len(target_counts)}")
    print(f"Total events: {total:,}")
    print(f"Duplicate events: {total - unique:,}")


def main():
    started_at = time.perf_counter()

    manifest.initialize_manifest()

    current = scan_partitions()

    loaded = manifest.get_loaded_partitions()

    changes = manifest.detect_changes(
        current,
        loaded,
    )

    print("\nIncremental ClickHouse loading")
    print("------------------------------")

    print(f"Available partitions: {len(current)}")
    print(f"Checkpointed partitions: {len(loaded)}")

    for status, dates in changes.items():
        print(f"{status.capitalize()}: {len(dates)}")

        for event_date in dates:
            print(f"  {event_date}")

    # Fail safely rather than automatically deleting data.
    if changes["removed"]:
        raise RuntimeError(
            "Removed Silver partitions require "
            "manual investigation"
        )

    client = create_client()

    try:
        target_counts = (
            get_target_partition_counts(client)
        )

        unexpected_dates = (
            set(target_counts) - set(current)
        )

        if unexpected_dates:
            raise RuntimeError(
                "Unexpected target partitions: "
                f"{sorted(unexpected_dates)}"
            )

        # Detect missing or count-inconsistent
        # destination partitions.
        repair_dates = []

        for event_date in changes["unchanged"]:
            expected_count = (
                loaded[event_date]["row_count"]
            )

            actual_count = target_counts.get(
                event_date,
                0,
            )

            if actual_count != expected_count:
                repair_dates.append(event_date)

        dates_to_load = sorted(
            set(changes["new"])
            | set(changes["modified"])
            | set(repair_dates)
        )

        skipped_dates = sorted(
            set(current) - set(dates_to_load)
        )

        # Clear any staging data left by an
        # interrupted previous execution.
        clear_staging(client)

        print("\nExecution plan")
        print("--------------")

        print(f"Partitions to load: {len(dates_to_load)}")
        print(f"Partitions to repair: {len(repair_dates)}")
        print(f"Partitions to skip: {len(skipped_dates)}")

        if not dates_to_load:
            print("\nNo partition reload required.")

        for event_date in dates_to_load:
            partition_started = time.perf_counter()

            print(f"\nProcessing partition: {event_date}")
            print("--------------------------------")

            if scan_partitions() != current:
                raise RuntimeError(
                    "Silver changed during loading"
                )

            clear_staging(client)

            try:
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

            finally:
                clear_staging(client)

            elapsed = (
                time.perf_counter()
                - partition_started
            )

            print(
                f"Partition completed in "
                f"{elapsed:.3f}s"
            )

        verify_final_state(
            client,
            current,
        )

        print("\nLoading completed successfully.")

        print(
            f"Partitions loaded: {len(dates_to_load)}"
        )

        print(
            f"Partitions skipped: {len(skipped_dates)}"
        )

        print(
            f"Total runtime: "
            f"{time.perf_counter() - started_at:.3f}s"
        )

    finally:
        client.close()


if __name__ == "__main__":
    main()

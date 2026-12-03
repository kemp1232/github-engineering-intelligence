
from datetime import date

from clickhouse_connect.driver.client import Client

from github_engineering_intelligence.loading.clickhouse_client import (
    create_client,
)

from github_engineering_intelligence.loading.partition_scanner import (
    scan_partitions,
)


from github_engineering_intelligence.loading.config import (
    TARGET_TABLE,
    STAGING_TABLE,
    SILVER_SERVER_PATH,
)

EVENT_COLUMNS = (
    "event_id",
    "event_type",
    "event_at",
    "is_public",
    "actor_id",
    "actor_login",
    "repo_id",
    "repo_name",
    "org_id",
    "org_login",
    "action",
    "issue_id",
    "issue_number",
    "issue_state",
    "issue_created_at",
    "issue_closed_at",
    "pr_id",
    "pr_number",
    "pr_state",
    "pr_merged",
    "pr_created_at",
    "pr_closed_at",
    "pr_merged_at",
    "source_file",
    "event_hour",
    "event_date",
)


def validate_partition_date(event_date: str):
    parsed = date.fromisoformat(event_date)

    if parsed.isoformat() != event_date:
        raise ValueError(
            f"Invalid partition date: {event_date}"
        )


def silver_source(event_date: str) -> str:
    validate_partition_date(event_date)

    return (
        f"file("
        f"'{SILVER_SERVER_PATH}/"
        f"event_date={event_date}/*.parquet', "
        f"Parquet)"
    )


def clear_staging(client: Client):
    client.command(
        f"TRUNCATE TABLE {STAGING_TABLE}"
    )


def stage_partition(
    client: Client,
    event_date: str,
):
    source = silver_source(event_date)

    staging_count = int(
        client.command(
            f"SELECT count() FROM {STAGING_TABLE}"
        )
    )

    if staging_count != 0:
        raise RuntimeError(
            "Staging table must be empty before loading"
        )

    columns = ", ".join(EVENT_COLUMNS)

    select_columns = ", ".join(
        "accurateCast(event_hour, 'UInt8')"
        if column == "event_hour"
        else column
        for column in EVENT_COLUMNS
    )

    client.command(f"""
        INSERT INTO {STAGING_TABLE}
        ({columns})
        SELECT {select_columns}
        FROM {source}
    """, settings={
        "insert_null_as_default": 0,
    })

    print(
        f"Partition staged: {event_date}"
    )


def validate_staging(
    client: Client,
    event_date: str,
) -> int:
    source = silver_source(event_date)

    source_count, source_unique = client.query(f"""
        SELECT
            count(),
            uniqExact(event_id)
        FROM {source}
    """).first_row

    staged_count, staged_unique = client.query(f"""
        SELECT
            count(),
            uniqExact(event_id)
        FROM {STAGING_TABLE}
    """).first_row

    if source_count == 0:
        raise RuntimeError(
            "Source partition is empty"
        )

    if source_count != source_unique:
        raise RuntimeError(
            "Source contains duplicate event IDs"
        )

    if source_count != staged_count:
        raise RuntimeError(
            "Staging record count mismatch"
        )

    if staged_count != staged_unique:
        raise RuntimeError(
            "Staging contains duplicate event IDs"
        )

    invalid_dates = int(client.command(f"""
        SELECT count()
        FROM {STAGING_TABLE}
        WHERE event_date != toDate('{event_date}')
    """))

    if invalid_dates != 0:
        raise RuntimeError(
            "Staging contains unexpected partition dates"
        )

    missing_events = int(client.command(f"""
        SELECT count()
        FROM {source} AS silver
        LEFT ANTI JOIN {STAGING_TABLE} AS staging
            ON silver.event_id = staging.event_id
    """))

    unexpected_events = int(client.command(f"""
        SELECT count()
        FROM {STAGING_TABLE} AS staging
        LEFT ANTI JOIN {source} AS silver
            ON staging.event_id = silver.event_id
    """))

    if missing_events or unexpected_events:
        raise RuntimeError(
            "Staging event identity mismatch"
        )

    comparisons = " OR ".join(
        f"NOT isNotDistinctFrom("
        f"silver.{column}, staging.{column})"
        for column in EVENT_COLUMNS
        if column != "event_id"
    )

    compared_events, mismatched_events = (
        client.query(f"""
            SELECT
                count(),
                countIf({comparisons})
            FROM {source} AS silver
            INNER JOIN {STAGING_TABLE} AS staging
                ON silver.event_id = staging.event_id
        """).first_row
    )

    if (
        compared_events != source_count
        or mismatched_events != 0
    ):
        raise RuntimeError(
            "Staging column-level reconciliation failed"
        )

    print("Staging record count: PASSED")
    print("Staging event uniqueness: PASSED")
    print("Staging partition identity: PASSED")
    print("Staging event identity: PASSED")
    print("Staging column reconciliation: PASSED")
    print(f"Verified events: {staged_count:,}")

    return staged_count


def verify_cross_partition_duplicates(
    client: Client,
    event_date: str,
):
    validate_partition_date(event_date)

    conflicts = int(client.command(f"""
        SELECT count()
        FROM {STAGING_TABLE} AS staging
        INNER JOIN {TARGET_TABLE} AS target
            ON staging.event_id = target.event_id
        WHERE target.event_date != toDate('{event_date}')
    """))

    if conflicts != 0:
        raise RuntimeError(
            f"Found {conflicts} cross-partition "
            f"event ID conflicts"
        )

    print("Cross-partition duplicate check: PASSED")


def main():
    event_date = "2026-11-02"

    before = scan_partitions()

    if event_date not in before:
        raise RuntimeError(
            "Requested Silver partition not found"
        )

    client = create_client()

    try:
        print("\nIncremental staging verification")
        print("--------------------------------")

        print(f"Partition: {event_date}")

        clear_staging(client)

        stage_partition(client, event_date)

        row_count = validate_staging(
            client,
            event_date,
        )

        verify_cross_partition_duplicates(
            client,
            event_date,
        )

        if scan_partitions() != before:
            raise RuntimeError(
                "Silver changed during staging"
            )

        print("Silver fingerprint verification: PASSED")

        print(f"\nStaged records: {row_count:,}")

        print("Staging verification: PASSED")

        print("Target table was not modified.")

    finally:
        try:
            clear_staging(client)
            print("Staging table cleared.")
        finally:
            client.close()


if __name__ == "__main__":
    main()

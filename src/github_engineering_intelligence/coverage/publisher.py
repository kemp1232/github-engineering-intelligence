from datetime import date, datetime, timezone

from github_engineering_intelligence.coverage.verified import (
    calculate_verified_coverage,
)

from github_engineering_intelligence.loading.clickhouse_client import (
    create_client,
)

from github_engineering_intelligence.loading.config import (
    DATABASE,
)


TARGET_TABLE = f"{DATABASE}.archive_coverage"

STAGING_TABLE = f"{DATABASE}.archive_coverage_staging"


COLUMNS = [
    "week_start",
    "expected_hours",
    "ingested_hours",
    "transformed_hours",
    "loaded_candidate_hours",
    "verified_loaded_hours",
    "coverage_pct",
    "verified_loaded_pct",
    "coverage_status",
    "published_at",
]


def prepare_rows(coverage: list[dict]) -> list[tuple]:

    published_at = datetime.now(timezone.utc)

    return [
        (
            date.fromisoformat(record["week_start"]),
            record["expected_hours"],
            record["ingested_hours"],
            record["transformed_hours"],
            record["loaded_candidate_hours"],
            record["verified_loaded_hours"],
            record["coverage_pct"],
            record["verified_loaded_pct"],
            record["coverage_status"],
            published_at,
        )
        for record in coverage
    ]


def validate_snapshot(
    client,
    table: str,
    expected_rows: list[tuple],
):

    result = client.query(f"""
        SELECT
            {", ".join(COLUMNS[:-1])}
        FROM {table}
        ORDER BY week_start
    """)

    actual = [
        tuple(row)
        for row in result.result_rows
    ]

    expected = sorted(
        [row[:-1] for row in expected_rows],
        key=lambda row: row[0],
    )

    if actual != expected:
        raise RuntimeError(
            f"Coverage snapshot mismatch in {table}"
        )

    total, unique = client.query(f"""
        SELECT
            count(),
            uniqExact(week_start)
        FROM {table}
    """).first_row

    if total != len(expected_rows):
        raise RuntimeError(
            "Unexpected coverage row count"
        )

    if total != unique:
        raise RuntimeError(
            "Duplicate coverage weeks detected"
        )


def publish_coverage():

    coverage = calculate_verified_coverage()

    if not coverage:
        raise RuntimeError(
            "No coverage records available. "
            "Publication aborted."
        )

    rows = prepare_rows(coverage)

    client = create_client()

    try:

        print("Publishing archive coverage")
        print("---------------------------")

        print(f"Weeks calculated: {len(rows)}")

        client.command(
            f"TRUNCATE TABLE {STAGING_TABLE}"
        )

        client.insert(
            STAGING_TABLE,
            rows,
            column_names=COLUMNS,
        )

        validate_snapshot(
            client,
            STAGING_TABLE,
            rows,
        )

        print("Staging validation: PASSED")

        client.command(f"""
            EXCHANGE TABLES
                {TARGET_TABLE}
            AND
                {STAGING_TABLE}
        """)

        validate_snapshot(
            client,
            TARGET_TABLE,
            rows,
        )

        print("Published snapshot validation: PASSED")

        client.command(
            f"TRUNCATE TABLE {STAGING_TABLE}"
        )

        print("\nArchive coverage published.")

        for record in coverage:

            print(
                f"{record['week_start']}: "
                f"{record['verified_loaded_hours']}/"
                f"{record['expected_hours']} hours "
                f"({record['verified_loaded_pct']}%)"
            )

    finally:
        client.close()


if __name__ == "__main__":
    publish_coverage()
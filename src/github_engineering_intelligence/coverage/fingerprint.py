import hashlib
import json

from github_engineering_intelligence.coverage.publisher import (
    COLUMNS,
    TARGET_TABLE,
)

from github_engineering_intelligence.loading.clickhouse_client import (
    create_client,
)


FINGERPRINT_COLUMNS = tuple(
    column
    for column in COLUMNS
    if column != "published_at"
)


def calculate_coverage_fingerprint(
    coverage: list[dict],
) -> str:

    if not coverage:
        raise RuntimeError(
            "Coverage snapshot is empty"
        )

    records = []

    for record in coverage:

        normalized = {
            column: record[column]
            for column in FINGERPRINT_COLUMNS
        }

        week_start = normalized["week_start"]

        if not isinstance(week_start, str):
            week_start = week_start.isoformat()

        normalized["week_start"] = week_start

        records.append(normalized)

    records.sort(
        key=lambda record: record["week_start"]
    )

    weeks = {
        record["week_start"]
        for record in records
    }

    if len(weeks) != len(records):
        raise RuntimeError(
            "Duplicate coverage weeks detected"
        )

    serialized = json.dumps(
        records,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


def get_published_coverage_fingerprint() -> str:

    client = create_client()

    try:

        result = client.query(f"""
            SELECT
                {", ".join(FINGERPRINT_COLUMNS)}
            FROM {TARGET_TABLE}
            ORDER BY week_start
        """)

        coverage = [
            dict(zip(FINGERPRINT_COLUMNS, row))
            for row in result.result_rows
        ]

        return calculate_coverage_fingerprint(
            coverage
        )

    finally:
        client.close()


def main():

    from github_engineering_intelligence.coverage.verified import (
        calculate_verified_coverage,
    )

    calculated = calculate_coverage_fingerprint(
        calculate_verified_coverage()
    )

    published = get_published_coverage_fingerprint()

    print("Coverage fingerprint verification")
    print("---------------------------------")

    print(f"Calculated: {calculated}")
    print(f"Published:  {published}")

    if calculated != published:
        raise RuntimeError(
            "Calculated and published coverage differ"
        )

    print("\nCoverage fingerprints match: PASSED")


if __name__ == "__main__":
    main()

import json

from pathlib import Path

from github_engineering_intelligence.loading.clickhouse_client import (
    create_client,
)

from github_engineering_intelligence.loading.config import (
    TARGET_TABLE,
)

def capture_snapshot() -> dict:
    client = create_client()

    try:
        result = client.query(f"""
            SELECT
                event_date,
                count(),
                uniqExact(event_id),
                sumWithOverflow(
                    cityHash64(
                        toJSONString(tuple(*))
                    )
                )
            FROM {TARGET_TABLE}
            GROUP BY event_date
            ORDER BY event_date
        """)

        snapshot = {}

        for event_date, count, unique, checksum in (
            result.result_rows
        ):
            if checksum is None:
                raise RuntimeError(
                    "Dataset checksum returned NULL"
                )

            snapshot[str(event_date)] = {
                "rows": count,
                "unique_events": unique,
                "checksum": str(checksum),
            }

        return snapshot

    finally:
        client.close()


def main():
    import argparse

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--output",
        type=Path,
        required=True,
    )

    args = parser.parse_args()

    snapshot = capture_snapshot()

    serialized = json.dumps(
        snapshot,
        indent=2,
        sort_keys=True,
    )

    args.output.write_text(serialized + "\n")

    print(serialized)
    print(f"\nSnapshot saved: {args.output}")


if __name__ == "__main__":
    main()

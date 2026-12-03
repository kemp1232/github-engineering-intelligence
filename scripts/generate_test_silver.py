
import json

from pathlib import Path
from tempfile import TemporaryDirectory

from github_engineering_intelligence.transformations.spark_session import (
    create_spark_session,
)

from github_engineering_intelligence.transformations.schemas import (
    GITHUB_EVENT_SCHEMA,
)

from github_engineering_intelligence.transformations.flatten import (
    flatten_events,
)

from github_engineering_intelligence.transformations.quality import (
    validate_events,
    deduplicate_events,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent

TEST_SILVER_PATH = (
    PROJECT_ROOT / "data/test/silver/events"
)


def make_event(
    event_id: str,
    event_type: str,
    created_at: str,
    actor_id: int,
    payload: dict,
) -> dict:
    return {
        "id": event_id,
        "type": event_type,
        "created_at": created_at,
        "public": True,
        "actor": {
            "id": actor_id,
            "login": f"test-user-{actor_id}",
        },
        "repo": {
            "id": 1001,
            "name": "test-org/test-repository",
        },
        "org": {
            "id": 2001,
            "login": "test-org",
        },
        "payload": payload,
    }


def generate_events() -> list[dict]:
    return [
        make_event(
            "test-001",
            "PushEvent",
            "2026-11-01T10:00:00Z",
            101,
            {},
        ),
        make_event(
            "test-002",
            "WatchEvent",
            "2026-11-01T11:00:00Z",
            102,
            {"action": "started"},
        ),
        make_event(
            "test-003",
            "IssuesEvent",
            "2026-11-02T10:00:00Z",
            101,
            {
                "action": "opened",
                "issue": {
                    "id": 3001,
                    "number": 1,
                    "state": "open",
                    "created_at": "2026-11-02T10:00:00Z",
                },
            },
        ),
        make_event(
            "test-004",
            "PullRequestEvent",
            "2026-11-02T11:00:00Z",
            102,
            {
                "action": "opened",
                "pull_request": {
                    "id": 4001,
                    "number": 2,
                    "state": "open",
                    "merged": False,
                    "created_at": "2026-11-02T11:00:00Z",
                },
            },
        ),
    ]


def main():
    events = generate_events()

    spark = create_spark_session()

    try:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "events.json"

            source.write_text(
                "\n".join(
                    json.dumps(event)
                    for event in events
                ) + "\n"
            )

            raw = (
                spark.read
                .schema(GITHUB_EVENT_SCHEMA)
                .option("mode", "PERMISSIVE")
                .json(str(source))
            )

            flattened = flatten_events(raw)

            valid, invalid = validate_events(
                flattened
            )

            clean = deduplicate_events(valid)

            assert invalid.count() == 0
            assert clean.count() == 4

            (
                clean.write
                .mode("overwrite")
                .option("compression", "snappy")
                .partitionBy("event_date")
                .parquet(str(TEST_SILVER_PATH))
            )

            verified = spark.read.parquet(
                str(TEST_SILVER_PATH)
            )

            assert verified.count() == 4

            verified.groupBy(
                "event_date"
            ).count().orderBy(
                "event_date"
            ).show()

            print("Synthetic Silver generation: PASSED")
            print(f"Output: {TEST_SILVER_PATH}")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()


import pytest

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


def create_event(**overrides):
    event = {
        "id": "1001",
        "type": "PullRequestEvent",
        "created_at": "2026-11-01T12:30:00Z",
        "public": True,
        "actor": {
            "id": 101,
            "login": "developer",
        },
        "repo": {
            "id": 201,
            "name": "example/repository",
        },
        "payload": {
            "action": "opened",
            "pull_request": {
                "id": 301,
                "number": 42,
                "state": "open",
            },
        },
    }

    event.update(overrides)

    return event


def create_dataframe(spark, events):
    return spark.createDataFrame(
        events,
        schema=GITHUB_EVENT_SCHEMA,
    )


def test_flatten_nested_fields(spark):
    raw_df = create_dataframe(
        spark,
        [create_event()],
    )

    row = flatten_events(raw_df).first()

    assert row.event_id == "1001"
    assert row.event_type == "PullRequestEvent"
    assert row.actor_id == 101
    assert row.actor_login == "developer"
    assert row.repo_id == 201
    assert row.repo_name == "example/repository"
    assert row.action == "opened"
    assert row.pr_id == 301
    assert row.pr_number == 42


def test_timestamp_conversion(spark):
    raw_df = create_dataframe(
        spark,
        [create_event()],
    )

    row = flatten_events(raw_df).first()

    assert row.event_at is not None
    assert str(row.event_date) == "2026-11-01"
    assert row.event_hour == 12


def test_valid_event(spark):
    raw_df = create_dataframe(
        spark,
        [create_event()],
    )

    valid, invalid = validate_events(
        flatten_events(raw_df)
    )

    assert valid.count() == 1
    assert invalid.count() == 0

    assert "rejection_reason" not in valid.columns
    assert "_corrupt_record" not in valid.columns


@pytest.mark.parametrize(
    "overrides,expected_reason",
    [
        (
            {"id": None},
            "missing_event_id",
        ),
        (
            {"id": "   "},
            "missing_event_id",
        ),
        (
            {"type": None},
            "missing_event_type",
        ),
        (
            {"created_at": "invalid-date"},
            "invalid_event_timestamp",
        ),
        (
            {"repo": {"id": None, "name": "example/repo"}},
            "missing_repo_id",
        ),
        (
            {"repo": {"id": 201, "name": None}},
            "missing_repo_name",
        ),
        (
            {"actor": {"id": None, "login": "developer"}},
            "missing_actor_id",
        ),
        (
            {"_corrupt_record": "invalid-json"},
            "malformed_json",
        ),
    ],
)
def test_invalid_events(
    spark,
    overrides,
    expected_reason,
):
    raw_df = create_dataframe(
        spark,
        [create_event(**overrides)],
    )

    valid, invalid = validate_events(
        flatten_events(raw_df)
    )

    assert valid.count() == 0

    rejected = invalid.collect()

    assert len(rejected) == 1
    assert rejected[0].rejection_reason == expected_reason


def test_deduplicate_events(spark):
    raw_df = create_dataframe(
        spark,
        [
            create_event(id="1001"),
            create_event(id="1001"),
            create_event(id="1002"),
        ],
    )

    valid, _ = validate_events(
        flatten_events(raw_df)
    )

    clean = deduplicate_events(valid)

    assert valid.count() == 3
    assert clean.count() == 2

    event_ids = {
        row.event_id
        for row in clean.select("event_id").collect()
    }

    assert event_ids == {"1001", "1002"}


def test_data_reconciliation(spark):
    raw_df = create_dataframe(
        spark,
        [
            create_event(id="1001"),
            create_event(id="1001"),
            create_event(id="1002"),
            create_event(id=None),
        ],
    )

    flattened = flatten_events(raw_df)

    valid, invalid = validate_events(flattened)

    clean = deduplicate_events(valid)

    raw_count = raw_df.count()
    valid_count = valid.count()
    invalid_count = invalid.count()
    clean_count = clean.count()

    duplicate_count = valid_count - clean_count

    assert raw_count == 4
    assert clean_count == 2
    assert invalid_count == 1
    assert duplicate_count == 1

    assert raw_count == (
        clean_count
        + invalid_count
        + duplicate_count
    )

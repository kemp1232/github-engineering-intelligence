
from github_engineering_intelligence.transformations.partition_planner import (
    plan_partitions,
)


def test_new_archive():
    processed = {
        "archive-a": {
            "event_dates": ["2026-11-01"],
        },
        "archive-b": {
            "event_dates": ["2026-11-02"],
        },
    }

    changes = {
        "new": ["archive-c"],
        "modified": [],
        "removed": [],
        "unchanged": ["archive-a", "archive-b"],
    }

    current_dates = {
        "archive-c": ["2026-11-02"],
    }

    result = plan_partitions(
        changes,
        processed,
        current_dates,
    )

    assert result == {
        "affected_dates": ["2026-11-02"],
        "archives_to_process": [
            "archive-b",
            "archive-c",
        ],
    }


def test_modified_archive_changes_date():
    processed = {
        "archive-a": {
            "event_dates": ["2026-11-01"],
        },
        "archive-b": {
            "event_dates": ["2026-11-02"],
        },
    }

    changes = {
        "new": [],
        "modified": ["archive-a"],
        "removed": [],
        "unchanged": ["archive-b"],
    }

    current_dates = {
        "archive-a": ["2026-11-02"],
    }

    result = plan_partitions(
        changes,
        processed,
        current_dates,
    )

    assert result == {
        "affected_dates": [
            "2026-11-01",
            "2026-11-02",
        ],
        "archives_to_process": [
            "archive-a",
            "archive-b",
        ],
    }


def test_removed_archive():
    processed = {
        "archive-a": {
            "event_dates": ["2026-11-01"],
        },
        "archive-b": {
            "event_dates": ["2026-11-02"],
        },
    }

    changes = {
        "new": [],
        "modified": [],
        "removed": ["archive-a"],
        "unchanged": ["archive-b"],
    }

    result = plan_partitions(
        changes,
        processed,
        {},
    )

    assert result == {
        "affected_dates": ["2026-11-01"],
        "archives_to_process": [],
    }


def test_unchanged_archives():
    processed = {
        "archive-a": {
            "event_dates": ["2026-11-01"],
        },
    }

    changes = {
        "new": [],
        "modified": [],
        "removed": [],
        "unchanged": ["archive-a"],
    }

    result = plan_partitions(
        changes,
        processed,
        {},
    )

    assert result == {
        "affected_dates": [],
        "archives_to_process": [],
    }


def test_archive_spanning_multiple_dates():
    processed = {
        "archive-a": {
            "event_dates": ["2026-11-01"],
        },
        "archive-b": {
            "event_dates": ["2026-11-02"],
        },
    }

    changes = {
        "new": ["archive-c"],
        "modified": [],
        "removed": [],
        "unchanged": ["archive-a", "archive-b"],
    }

    result = plan_partitions(
        changes,
        processed,
        {
            "archive-c": [
                "2026-11-01",
                "2026-11-02",
            ],
        },
    )

    assert result == {
        "affected_dates": [
            "2026-11-01",
            "2026-11-02",
        ],
        "archives_to_process": [
            "archive-a",
            "archive-b",
            "archive-c",
        ],
    }

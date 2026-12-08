from copy import deepcopy
from datetime import date

import pytest

from github_engineering_intelligence.coverage.fingerprint import (
    calculate_coverage_fingerprint,
)


@pytest.fixture
def coverage():

    return [
        {
            "week_start": "2026-10-26",
            "expected_hours": 168,
            "ingested_hours": 10,
            "transformed_hours": 10,
            "loaded_candidate_hours": 10,
            "verified_loaded_hours": 10,
            "coverage_pct": 5.95,
            "verified_loaded_pct": 5.95,
            "coverage_status": "partial",
        },
        {
            "week_start": "2026-11-02",
            "expected_hours": 168,
            "ingested_hours": 12,
            "transformed_hours": 12,
            "loaded_candidate_hours": 12,
            "verified_loaded_hours": 12,
            "coverage_pct": 7.14,
            "verified_loaded_pct": 7.14,
            "coverage_status": "partial",
        },
    ]


def test_fingerprint_is_deterministic(coverage):

    first = calculate_coverage_fingerprint(
        coverage
    )

    second = calculate_coverage_fingerprint(
        deepcopy(coverage)
    )

    assert first == second
    assert len(first) == 64


def test_row_order_does_not_change_fingerprint(
    coverage,
):

    assert calculate_coverage_fingerprint(
        coverage
    ) == calculate_coverage_fingerprint(
        list(reversed(coverage))
    )


def test_publication_timestamp_is_ignored(
    coverage,
):

    first = deepcopy(coverage)
    second = deepcopy(coverage)

    for record in first:
        record["published_at"] = (
            "2026-12-07T07:00:00Z"
        )

    for record in second:
        record["published_at"] = (
            "2026-12-07T08:00:00Z"
        )

    assert calculate_coverage_fingerprint(
        first
    ) == calculate_coverage_fingerprint(
        second
    )


def test_changed_coverage_changes_fingerprint(
    coverage,
):

    changed = deepcopy(coverage)

    changed[0]["ingested_hours"] = 11

    assert calculate_coverage_fingerprint(
        coverage
    ) != calculate_coverage_fingerprint(
        changed
    )


def test_removed_week_changes_fingerprint(
    coverage,
):

    assert calculate_coverage_fingerprint(
        coverage
    ) != calculate_coverage_fingerprint(
        coverage[:1]
    )


def test_date_representation_is_normalized(
    coverage,
):

    changed = deepcopy(coverage)

    for record in changed:

        record["week_start"] = date.fromisoformat(
            record["week_start"]
        )

    assert calculate_coverage_fingerprint(
        coverage
    ) == calculate_coverage_fingerprint(
        changed
    )


def test_duplicate_weeks_are_rejected(coverage):

    duplicated = coverage + [
        deepcopy(coverage[0])
    ]

    with pytest.raises(
        RuntimeError,
        match="Duplicate coverage weeks",
    ):

        calculate_coverage_fingerprint(
            duplicated
        )


def test_empty_snapshot_is_rejected():

    with pytest.raises(
        RuntimeError,
        match="Coverage snapshot is empty",
    ):

        calculate_coverage_fingerprint([])
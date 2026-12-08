from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest

from github_engineering_intelligence.coverage.publisher import (
    prepare_rows,
    validate_snapshot,
    publish_coverage,
    TARGET_TABLE,
    STAGING_TABLE,
)


SAMPLE_COVERAGE = [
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
    }
]


def test_prepare_rows():

    rows = prepare_rows(SAMPLE_COVERAGE)

    assert len(rows) == 1
    assert len(rows[0]) == 10

    assert rows[0][0] == date(2026, 11, 2)
    assert rows[0][1] == 168
    assert rows[0][5] == 12
    assert rows[0][7] == 7.14
    assert rows[0][8] == "partial"

    assert isinstance(rows[0][9], datetime)
    assert rows[0][9].tzinfo is not None


def test_validate_matching_snapshot():

    rows = prepare_rows(SAMPLE_COVERAGE)

    client = MagicMock()

    data_result = MagicMock()
    data_result.result_rows = [
        rows[0][:-1]
    ]

    count_result = MagicMock()
    count_result.first_row = (1, 1)

    client.query.side_effect = [
        data_result,
        count_result,
    ]

    validate_snapshot(
        client,
        TARGET_TABLE,
        rows,
    )


def test_validate_mismatched_snapshot():

    rows = prepare_rows(SAMPLE_COVERAGE)

    client = MagicMock()

    result = MagicMock()
    result.result_rows = []

    client.query.return_value = result

    with pytest.raises(
        RuntimeError,
        match="Coverage snapshot mismatch",
    ):
        validate_snapshot(
            client,
            TARGET_TABLE,
            rows,
        )


def test_empty_coverage_aborts_publication():

    with patch(
        "github_engineering_intelligence.coverage.publisher"
        ".calculate_verified_coverage",
        return_value=[],
    ), patch(
        "github_engineering_intelligence.coverage.publisher"
        ".create_client",
    ) as create_client:

        with pytest.raises(
            RuntimeError,
            match="No coverage records available",
        ):
            publish_coverage()

        create_client.assert_not_called()


def test_successful_publication():

    client = MagicMock()

    with patch(
        "github_engineering_intelligence.coverage.publisher"
        ".calculate_verified_coverage",
        return_value=SAMPLE_COVERAGE,
    ), patch(
        "github_engineering_intelligence.coverage.publisher"
        ".create_client",
        return_value=client,
    ), patch(
        "github_engineering_intelligence.coverage.publisher"
        ".validate_snapshot",
    ) as validate:

        publish_coverage()

        client.insert.assert_called_once()

        assert validate.call_count == 2

        commands = [
            call.args[0]
            for call in client.command.call_args_list
        ]

        assert commands[0] == (
            f"TRUNCATE TABLE {STAGING_TABLE}"
        )

        assert "EXCHANGE TABLES" in commands[1]

        assert TARGET_TABLE in commands[1]
        assert STAGING_TABLE in commands[1]

        assert commands[2] == (
            f"TRUNCATE TABLE {STAGING_TABLE}"
        )

        client.close.assert_called_once()


def test_staging_failure_prevents_exchange():

    client = MagicMock()

    with patch(
        "github_engineering_intelligence.coverage.publisher"
        ".calculate_verified_coverage",
        return_value=SAMPLE_COVERAGE,
    ), patch(
        "github_engineering_intelligence.coverage.publisher"
        ".create_client",
        return_value=client,
    ), patch(
        "github_engineering_intelligence.coverage.publisher"
        ".validate_snapshot",
        side_effect=RuntimeError(
            "Staging validation failed"
        ),
    ):

        with pytest.raises(
            RuntimeError,
            match="Staging validation failed",
        ):
            publish_coverage()

        commands = [
            call.args[0]
            for call in client.command.call_args_list
        ]

        assert not any(
            "EXCHANGE TABLES" in command
            for command in commands
        )

        client.close.assert_called_once()
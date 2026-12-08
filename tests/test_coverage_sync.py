from unittest.mock import Mock

import pytest

from github_engineering_intelligence.coverage import sync


@pytest.fixture
def dependencies(monkeypatch):

    calculate = Mock(
        return_value=[{"test": "coverage"}]
    )

    fingerprint = Mock(
        return_value="coverage-v1"
    )

    published = Mock(
        return_value="coverage-v1"
    )

    publish = Mock()

    monkeypatch.setattr(
        sync,
        "calculate_verified_coverage",
        calculate,
    )

    monkeypatch.setattr(
        sync,
        "calculate_coverage_fingerprint",
        fingerprint,
    )

    monkeypatch.setattr(
        sync,
        "get_published_coverage_fingerprint",
        published,
    )

    monkeypatch.setattr(
        sync,
        "publish_coverage",
        publish,
    )

    return {
        "calculate": calculate,
        "fingerprint": fingerprint,
        "published": published,
        "publish": publish,
    }


def test_unchanged_coverage_skips_publication(
    dependencies,
):

    result = sync.synchronize_coverage()

    assert result == {
        "status": "unchanged",
        "coverage_fingerprint": "coverage-v1",
        "published": False,
    }

    dependencies["publish"].assert_not_called()


def test_changed_coverage_is_published(
    dependencies,
):

    dependencies["published"].side_effect = [
        "old-coverage",
        "coverage-v1",
    ]

    result = sync.synchronize_coverage()

    assert result == {
        "status": "updated",
        "coverage_fingerprint": "coverage-v1",
        "published": True,
    }

    dependencies["publish"].assert_called_once()


def test_publication_mismatch_is_rejected(
    dependencies,
):

    dependencies["published"].side_effect = [
        "old-coverage",
        "unexpected-coverage",
    ]

    with pytest.raises(
        RuntimeError,
        match="does not match calculated coverage",
    ):

        sync.synchronize_coverage()


def test_coverage_change_during_publication(
    dependencies,
):

    dependencies["published"].side_effect = [
        "old-coverage",
        "coverage-v1",
    ]

    dependencies["fingerprint"].side_effect = [
        "coverage-v1",
        "coverage-v2",
    ]

    with pytest.raises(
        RuntimeError,
        match="Coverage changed during publication",
    ):

        sync.synchronize_coverage()


def test_publication_failure_is_propagated(
    dependencies,
):

    dependencies["published"].return_value = (
        "old-coverage"
    )

    dependencies["publish"].side_effect = (
        RuntimeError("Publication failed")
    )

    with pytest.raises(
        RuntimeError,
        match="Publication failed",
    ):

        sync.synchronize_coverage()


def test_calculation_failure_prevents_publication(
    dependencies,
):

    dependencies["calculate"].side_effect = (
        RuntimeError("Coverage calculation failed")
    )

    with pytest.raises(
        RuntimeError,
        match="Coverage calculation failed",
    ):

        sync.synchronize_coverage()

    dependencies["publish"].assert_not_called()
    dependencies["published"].assert_not_called()


def test_database_failure_prevents_publication(
    dependencies,
):

    dependencies["published"].side_effect = (
        RuntimeError("Database unavailable")
    )

    with pytest.raises(
        RuntimeError,
        match="Database unavailable",
    ):

        sync.synchronize_coverage()

    dependencies["publish"].assert_not_called()
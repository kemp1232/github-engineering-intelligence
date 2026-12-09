from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import yaml
from conftest import REPO_ROOT

from github_engineering_intelligence.ingestion.bronze import DirectoryArchiveSource
from github_engineering_intelligence.ops.budgets import (
    GB,
    BudgetExceededError,
    Deadline,
    UploadBudget,
    check_d1_rows,
    check_upload,
    estimate_operations,
    load_budgets,
)
from github_engineering_intelligence.pipeline import _select_hours

BUDGETS = load_budgets(REPO_ROOT / "config" / "budgets.yml")


def test_hard_stop_before_exceeding():
    decision = check_upload(int(9.4 * GB), int(0.2 * GB), BUDGETS)
    assert decision.level == "hard_stop"
    budget = UploadBudget(BUDGETS, int(9.4 * GB))
    with pytest.raises(BudgetExceededError):
        budget.reserve(int(0.2 * GB))
    assert budget.used_bytes == int(9.4 * GB)  # nothing reserved


def test_warn_level():
    assert check_upload(int(7.9 * GB), int(0.2 * GB), BUDGETS).level == "warn"
    assert check_upload(int(1 * GB), 100, BUDGETS).level == "ok"
    budget = UploadBudget(BUDGETS, int(7.95 * GB))
    budget.reserve(int(0.1 * GB))
    assert budget.warnings


def test_max_archives_bounds_scheduled_and_backfill(meta, tmp_path):
    now = datetime(2026, 11, 10, 12)
    scheduled = _select_hours(
        "scheduled", meta, DirectoryArchiveSource(tmp_path), now, datetime(2026, 11, 1), None, 12
    )
    assert len(scheduled) == 12
    assert scheduled[0] == datetime(2026, 11, 1)
    start = datetime(2026, 11, 1)
    with pytest.raises(ValueError, match="max_archives"):
        _select_hours("backfill", meta, None, now, start, start + timedelta(hours=169), 168)
    hours = _select_hours("backfill", meta, None, now, start, start + timedelta(hours=168), 168)
    assert len(hours) == 168
    assert BUDGETS.max_archives_scheduled == 12
    assert BUDGETS.max_archives_backfill == 168


def test_budget_minutes_deadline_stops_ingest():
    now = [datetime(2026, 11, 1, 0, 0)]
    deadline = Deadline(now[0], 60, 15, lambda: now[0])
    assert deadline.ingest_allowed()
    now[0] += timedelta(minutes=44)
    assert deadline.ingest_allowed()
    now[0] += timedelta(minutes=1)
    assert not deadline.ingest_allowed()  # 15 minutes reserved for Gold
    assert not deadline.expired()
    now[0] += timedelta(minutes=15)
    assert deadline.expired()
    with pytest.raises(ValueError):
        Deadline(now[0], 0, 15, lambda: now[0])


def test_budget_minutes_override_capped_by_config():
    start = datetime(2026, 11, 1, 0, 0)
    clock = lambda: start  # noqa: E731
    capped = Deadline.for_run(BUDGETS, clock, budget_minutes=10_000)
    assert capped.end == start + timedelta(minutes=BUDGETS.max_runtime_minutes)
    shorter = Deadline.for_run(BUDGETS, clock, budget_minutes=30)
    assert shorter.end == start + timedelta(minutes=30)
    default = Deadline.for_run(BUDGETS, clock)
    assert default.end == start + timedelta(minutes=BUDGETS.max_runtime_minutes)


def test_stale_processing_must_not_exceed_lock_ttl(tmp_path):
    assert BUDGETS.stale_processing_minutes <= BUDGETS.lock_ttl_minutes
    raw = yaml.safe_load((REPO_ROOT / "config" / "budgets.yml").read_text())
    raw["pipeline"].update({"lock_ttl_minutes": 90, "stale_processing_minutes": 120})
    path = tmp_path / "budgets.yml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ValueError, match="stale_processing_minutes <= pipeline.lock_ttl"):
        load_budgets(path)


def test_operation_estimate_and_d1_budget():
    estimate = estimate_operations(12, 2, 80)
    assert estimate.class_a > 0 and estimate.class_b > 0
    check_d1_rows(estimate, BUDGETS)
    with pytest.raises(BudgetExceededError):
        check_d1_rows(estimate, BUDGETS, rows_written_today=50_000)

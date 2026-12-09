from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import yaml
from helpers.gold_env import EVENTS_DIR, REPO_ROOT, gold_settings

from github_engineering_intelligence.fixtures import materialize_events
from github_engineering_intelligence.ingestion.bronze import DirectoryArchiveSource
from github_engineering_intelligence.metadata.executor import SqliteExecutor
from github_engineering_intelligence.metadata.migrations import apply_migrations
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.ops.lock import PIPELINE_LOCK
from github_engineering_intelligence.pipeline import run_pipeline
from github_engineering_intelligence.storage.local import LocalObjectStore

NOW = datetime(2026, 11, 9, 2, 30)  # scheduled window ends at 2026-11-09T00:00


@pytest.fixture
def pipe(tmp_path):
    def make(**extra):
        settings = gold_settings(tmp_path, **extra)
        ex = SqliteExecutor(settings.sqlite_path)
        apply_migrations(ex)
        source = tmp_path / "source"
        materialize_events(EVENTS_DIR, source)
        made.append(ex)
        return (
            settings,
            LocalObjectStore(settings.local_root),
            MetadataStore(ex, lambda: NOW),
            DirectoryArchiveSource(source),
        )

    made: list = []
    yield make
    for ex in made:
        ex.close()


def _run(settings, store, meta, source, **kwargs):
    return run_pipeline(
        settings,
        store=store,
        meta=meta,
        mode=kwargs.pop("mode", "scheduled"),
        source=source,
        start=kwargs.pop("start", datetime(2026, 11, 8, 22)),
        clock=lambda: NOW,
        log=lambda s: None,
        min_valid_line_ratio=0.5,
        **kwargs,
    )


def test_lock_held_skips_with_exit_2(pipe):
    settings, store, meta, source = pipe()
    assert meta.acquire_lock(PIPELINE_LOCK, "someone-else", timedelta(minutes=90))
    summary = _run(settings, store, meta, source)
    assert summary.exit_code == 2 and summary.status == "skipped_locked"
    assert meta.list_archives() == []
    assert meta.list_runs()[0].status == "skipped_locked"


def test_stopped_budget_exit_3(pipe, tmp_path):
    raw = yaml.safe_load((REPO_ROOT / "config" / "budgets.yml").read_text())
    raw["r2"].update({"warn_gb": 1e-9, "hard_gb": 1e-9})  # 1 byte
    path = tmp_path / "budgets.yml"
    path.write_text(yaml.safe_dump(raw))
    settings, store, meta, source = pipe(GEI_BUDGETS_PATH=str(path))
    summary = _run(settings, store, meta, source)
    assert summary.exit_code == 3 and summary.status == "stopped_budget"
    assert list(store.list("bronze/")) == []
    assert meta.list_runs()[0].status == "stopped_budget"
    # The lock is released for the next run.
    assert meta.acquire_lock(PIPELINE_LOCK, "next", timedelta(minutes=1))


def test_invalid_mode_rejected(pipe):
    settings, store, meta, source = pipe()
    with pytest.raises(ValueError):
        _run(settings, store, meta, source, mode="weekly")


@pytest.mark.integration
def test_scheduled_end_to_end_local_store_then_no_op(pipe):
    settings, store, meta, source = pipe()
    first = _run(settings, store, meta, source)
    assert first.exit_code == 0 and first.status == "succeeded", first
    assert first.stats["ingest"] == {"success": 2}
    assert first.stats["gold"]["status"] == "published"
    assert store.head("gold/current.json") is not None

    second = _run(settings, store, meta, source)
    assert second.exit_code == 0 and second.status == "no_op", second
    statuses = {r.run_id: r.status for r in meta.list_runs()}
    assert statuses == {first.run_id: "succeeded", second.run_id: "no_op"}


@pytest.mark.integration
def test_backfill_directory_with_gaps_attempts_only_present_hours(pipe):
    settings, store, meta, source = pipe()
    # The window holds 15 hours; the directory has files for 22, 23, 0 and 12 only.
    summary = _run(
        settings,
        store,
        meta,
        source,
        mode="backfill",
        start=datetime(2026, 11, 8, 22),
        end=datetime(2026, 11, 9, 13),
    )
    assert summary.exit_code == 0, summary
    assert summary.stats["ingest_planned"] == 4
    assert summary.stats["ingest"] == {"success": 4}
    assert meta.list_archives(statuses=["missing", "failed"]) == []
    assert [a.archive_hour for a in meta.list_archives()] == [
        "2026-11-08T22:00:00Z",
        "2026-11-08T23:00:00Z",
        "2026-11-09T00:00:00Z",
        "2026-11-09T12:00:00Z",
    ]


@pytest.mark.integration
def test_busy_archive_does_not_abort_the_run(pipe):
    settings, store, meta, source = pipe()
    meta.begin_archive("2026-11-08T23:00:00Z", "u", "other-worker")  # fresh foreign lease
    summary = _run(
        settings,
        store,
        meta,
        source,
        mode="backfill",
        start=datetime(2026, 11, 8, 22),
        end=datetime(2026, 11, 9, 13),
    )
    assert summary.exit_code == 0, summary
    assert summary.stats["ingest"] == {"success": 3, "busy": 1}
    busy = meta.get_archive("2026-11-08T23:00:00Z")
    assert busy.status == "processing" and busy.lease_owner == "other-worker"
    assert meta.list_archives(statuses=["failed", "missing"]) == []

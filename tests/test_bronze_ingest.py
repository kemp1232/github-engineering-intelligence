import dataclasses
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from helpers.bronze_factory import archive_name, make_event, write_archive
from helpers.fakes import FakeResponse, FakeSession

from github_engineering_intelligence.ingestion.bronze import (
    DirectoryArchiveSource,
    HttpArchiveSource,
    ingest_hour,
)
from github_engineering_intelligence.ops.budgets import (
    BudgetExceededError,
    UploadBudget,
    load_budgets,
)
from github_engineering_intelligence.ops.failpoints import InjectedFailure
from github_engineering_intelligence.storage.base import sha256_path
from github_engineering_intelligence.storage.keys import bronze_key

HOUR = datetime(2026, 11, 1, 0)
HOUR_KEY = "2026-11-01T00:00:00Z"


@pytest.fixture
def source_dir(tmp_path):
    root = tmp_path / "source"
    write_archive(root / archive_name(2026, 11, 1, 0), [make_event() for _ in range(3)])
    return root


def ingest(store, meta, settings, source, **kwargs):
    return ingest_hour(
        HOUR, store=store, meta=meta, settings=settings, source=source, owner="test", **kwargs
    )


class CountingStore:
    """Wraps a store, counting puts and optionally tampering with HEAD results."""

    def __init__(self, inner, *, head_size_delta=0):
        self.inner = inner
        self.puts = 0
        self.head_size_delta = head_size_delta

    def put(self, *args, **kwargs):
        self.puts += 1
        return self.inner.put(*args, **kwargs)

    def head(self, key):
        info = self.inner.head(key)
        if info is not None and self.head_size_delta:
            info = dataclasses.replace(info, size=info.size + self.head_size_delta)
        return info

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_success_after_upload_and_head_verify(store, meta, settings, source_dir):
    outcome = ingest(store, meta, settings, DirectoryArchiveSource(source_dir))
    archive = source_dir / archive_name(2026, 11, 1, 0)
    assert outcome.status == "success"
    assert outcome.content_hash == sha256_path(archive)
    record = meta.get_archive(HOUR_KEY)
    assert record.status == "success"
    assert (
        record.object_key
        == bronze_key(HOUR)
        == "bronze/year=2026/month=11/day=01/hour=00/events.json.gz"
    )
    assert record.size_bytes == archive.stat().st_size and record.line_count == 3
    head = store.head(record.object_key)
    assert head.sha256 == outcome.content_hash
    assert head.metadata["source_url"].endswith("/2026-11-01-0.json.gz")
    assert list(Path(settings.work_dir).iterdir()) == []  # temp files cleaned


def test_head_size_mismatch_marks_failed(store, meta, settings, source_dir):
    tampered = CountingStore(store, head_size_delta=1)
    outcome = ingest(tampered, meta, settings, DirectoryArchiveSource(source_dir))
    assert outcome.status == "failed" and "verification" in outcome.error
    assert meta.get_archive(HOUR_KEY).status == "failed"


def test_missing_on_404(store, meta, settings):
    source = HttpArchiveSource(session=FakeSession([FakeResponse(404)]), sleep=lambda s: None)
    outcome = ingest(store, meta, settings, source)
    assert outcome.status == "missing"
    record = meta.get_archive(HOUR_KEY)
    assert record.status == "missing" and record.attempt_count == 1
    assert store.head(bronze_key(HOUR)) is None


def test_failed_on_corrupt(store, meta, settings, tmp_path):
    root = tmp_path / "bad"
    root.mkdir()
    (root / archive_name(2026, 11, 1, 0)).write_bytes(b"not gzip")
    outcome = ingest(store, meta, settings, DirectoryArchiveSource(root))
    assert outcome.status == "failed" and "corrupt_gzip" in outcome.error
    assert meta.get_archive(HOUR_KEY).status == "failed"
    assert store.head(bronze_key(HOUR)) is None


def test_idempotent_unchanged_skips_upload(store, meta, settings, source_dir):
    counting = CountingStore(store)
    source = DirectoryArchiveSource(source_dir)
    assert ingest(counting, meta, settings, source).status == "success"
    assert ingest(counting, meta, settings, source).status == "skipped"
    rechecked = ingest(counting, meta, settings, source, force_recheck=True)
    assert rechecked.status == "unchanged"
    assert counting.puts == 1
    record = meta.get_archive(HOUR_KEY)
    assert record.status == "success" and record.attempt_count == 2


def test_changed_hash_reuploads(store, meta, settings, source_dir):
    source = DirectoryArchiveSource(source_dir)
    first = ingest(store, meta, settings, source)
    write_archive(source_dir / archive_name(2026, 11, 1, 0), [make_event() for _ in range(4)])
    second = ingest(store, meta, settings, source, force_recheck=True)
    assert second.status == "success" and second.content_hash != first.content_hash
    assert meta.get_archive(HOUR_KEY).content_hash == second.content_hash
    assert store.head(bronze_key(HOUR)).sha256 == second.content_hash


def test_dir_source_imports(tmp_path):
    root = tmp_path / "dir"
    for hour in (10, 2, 0):
        write_archive(root / archive_name(2026, 11, 2, hour), [make_event()])
    (root / "notes.txt").write_text("ignored")
    (root / "garbage.json.gz").write_bytes(b"x")
    source = DirectoryArchiveSource(root)
    assert source.available_hours() == [
        datetime(2026, 11, 2, 0),
        datetime(2026, 11, 2, 2),
        datetime(2026, 11, 2, 10),
    ]


def test_archive_leased_by_another_worker_is_busy_not_failed(store, meta, settings, source_dir):
    attempt = meta.begin_archive(HOUR_KEY, "u", "other-worker")
    outcome = ingest(store, meta, settings, DirectoryArchiveSource(source_dir))
    assert outcome.status == "busy" and "another worker" in outcome.error
    record = meta.get_archive(HOUR_KEY)
    assert (record.status, record.lease_owner, record.attempt_count) == (
        "processing",
        "other-worker",
        attempt,
    )
    assert store.head(bronze_key(HOUR)) is None


def test_dry_run_no_writes(store, meta, settings, source_dir):
    outcome = ingest(store, meta, settings, DirectoryArchiveSource(source_dir), dry_run=True)
    assert outcome.status == "dry_run"
    assert meta.get_archive(HOUR_KEY) is None
    assert list(store.list("")) == []


def test_budget_hard_stop_before_upload(store, meta, settings, source_dir):
    budgets = load_budgets(REPO_ROOT / "config" / "budgets.yml")
    budget = UploadBudget(budgets, used_bytes=budgets.r2_hard_bytes - 10)
    with pytest.raises(BudgetExceededError):
        ingest(store, meta, settings, DirectoryArchiveSource(source_dir), budget=budget)
    assert store.head(bronze_key(HOUR)) is None
    record = meta.get_archive(HOUR_KEY)
    assert record.status == "failed" and record.error_message.startswith("budget")


def test_failpoint_after_bronze_upload_leaves_processing_then_recovered(
    store, meta, settings, source_dir, clock, monkeypatch
):
    source = DirectoryArchiveSource(source_dir)
    monkeypatch.setenv("GEI_FAIL_AT", "after_bronze_upload")
    with pytest.raises(InjectedFailure):
        ingest(store, meta, settings, source)
    assert meta.get_archive(HOUR_KEY).status == "processing"
    assert store.head(bronze_key(HOUR)) is not None  # uploaded, not yet recorded
    monkeypatch.delenv("GEI_FAIL_AT")

    clock.advance(hours=3)
    assert meta.recover_stale_processing(timedelta(hours=2)) == [HOUR_KEY]
    outcome = ingest(store, meta, settings, source)
    assert outcome.status == "success"
    record = meta.get_archive(HOUR_KEY)
    assert record.status == "success" and record.attempt_count == 2

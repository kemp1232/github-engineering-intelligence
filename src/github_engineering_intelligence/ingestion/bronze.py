"""Bronze ingestion: fetch one GH Archive hour, validate, upload, verify, record.

State machine (archives table): begin -> processing; success only after the object is
uploaded and a HEAD confirms size and sha256. 404 -> missing; anything else -> failed.
Re-running with an identical archive does not upload again (``unchanged``); a different
content hash re-uploads. An archive another worker holds a fresh lease on is ``busy``:
left alone, not recorded as a failure.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

from github_engineering_intelligence.config import Settings
from github_engineering_intelligence.ingestion.archive import (
    ArchiveUnavailableError,
    CorruptedArchiveError,
    sha256_file,
    validate_archive,
)
from github_engineering_intelligence.ingestion.downloader import (
    archive_filename,
    download_to,
    source_url,
)
from github_engineering_intelligence.metadata.store import ArchiveBusyError, MetadataStore
from github_engineering_intelligence.ops.budgets import BudgetExceededError, UploadBudget
from github_engineering_intelligence.ops.failpoints import InjectedFailure, failpoint
from github_engineering_intelligence.storage.base import ObjectStore
from github_engineering_intelligence.storage.keys import bronze_key
from github_engineering_intelligence.timeutil import hour_str, require_full_hour

IngestStatus = Literal["success", "skipped", "missing", "failed", "unchanged", "dry_run", "busy"]
DEFAULT_MIN_VALID_LINE_RATIO = 0.99


class UploadVerificationError(RuntimeError):
    pass


@dataclass(frozen=True)
class IngestOutcome:
    hour: str
    status: IngestStatus
    content_hash: str | None = None
    size: int | None = None
    error: str | None = None


class ArchiveSource(Protocol):
    def fetch(self, hour: datetime, dest: Path) -> Path: ...


class HttpArchiveSource:
    """Downloads from data.gharchive.org."""

    def __init__(self, session=None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.session = session
        self.sleep = sleep

    def fetch(self, hour: datetime, dest: Path) -> Path:
        return download_to(hour, dest, session=self.session, sleep=self.sleep)


class DirectoryArchiveSource:
    """Imports archives already on disk, named like GH Archive (``YYYY-MM-DD-H.json.gz``)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def available_hours(self) -> list[datetime]:
        hours = []
        for path in self.root.glob("*.json.gz"):
            stem = path.name.removesuffix(".json.gz")
            try:
                day, hour = stem.rsplit("-", 1)
                hours.append(datetime.fromisoformat(day).replace(hour=int(hour)))
            except ValueError:
                continue
        return sorted(hours)

    def fetch(self, hour: datetime, dest: Path) -> Path:
        source = self.root / archive_filename(hour)
        if not source.is_file():
            raise ArchiveUnavailableError(f"archive not found in directory: {source}")
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        return dest


def _min_ratio(settings: Settings, budget: UploadBudget | None) -> float:
    if budget is not None:
        return budget.budgets.min_valid_line_ratio
    return DEFAULT_MIN_VALID_LINE_RATIO


def ingest_hour(
    hour: datetime,
    *,
    store: ObjectStore,
    meta: MetadataStore,
    settings: Settings,
    source: ArchiveSource,
    owner: str,
    force_recheck: bool = False,
    dry_run: bool = False,
    budget: UploadBudget | None = None,
    min_valid_line_ratio: float | None = None,
) -> IngestOutcome:
    hour = require_full_hour(hour)
    key_hour = hour_str(hour)
    existing = meta.get_archive(key_hour)
    if existing is not None and existing.status == "success" and not force_recheck:
        return IngestOutcome(key_hour, "skipped", existing.content_hash, existing.size_bytes)
    if dry_run:
        return IngestOutcome(key_hour, "dry_run")

    ratio = min_valid_line_ratio or _min_ratio(settings, budget)
    object_key = bronze_key(hour)
    try:
        attempt = meta.begin_archive(key_hour, source_url(hour), owner)
    except ArchiveBusyError as error:
        # Another worker holds a fresh lease: not ingested here, and not a failure.
        return IngestOutcome(key_hour, "busy", error=str(error))
    settings.work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=settings.work_dir, prefix="bronze-") as tmp:
        try:
            path = source.fetch(hour, Path(tmp) / archive_filename(hour))
            validation = validate_archive(path, min_valid_line_ratio=ratio)
            if not validation.ok:
                raise CorruptedArchiveError(f"archive rejected: {validation.reason}")
            sha = sha256_file(path)
            size = path.stat().st_size

            if existing is not None and existing.content_hash == sha:
                info = store.head(object_key)
                if info is not None and info.size == size and info.sha256 == sha:
                    meta.complete_archive_success(
                        key_hour, attempt, object_key, sha, size, validation.line_count
                    )
                    return IngestOutcome(key_hour, "unchanged", sha, size)

            if budget is not None:
                budget.reserve(size)
            store.put(
                object_key,
                path,
                content_type="application/gzip",
                metadata={"source_url": source_url(hour), "archive_hour": key_hour},
            )
            info = store.head(object_key)
            if info is None or info.size != size or info.sha256 != sha:
                raise UploadVerificationError(
                    f"uploaded object {object_key} failed verification "
                    f"(expected size={size} sha256={sha}, got {info})"
                )
            failpoint("after_bronze_upload")
            meta.complete_archive_success(
                key_hour, attempt, object_key, sha, size, validation.line_count
            )
            return IngestOutcome(key_hour, "success", sha, size)
        except ArchiveUnavailableError as error:
            meta.complete_archive_failure(key_hour, attempt, "missing", str(error))
            return IngestOutcome(key_hour, "missing", error=str(error))
        except InjectedFailure:
            raise  # leave the row in processing; stale recovery handles it
        except BudgetExceededError as error:
            meta.complete_archive_failure(key_hour, attempt, "failed", f"budget: {error}")
            raise
        except Exception as error:  # every other failure is recorded as failed
            meta.complete_archive_failure(key_hour, attempt, "failed", str(error))
            return IngestOutcome(key_hour, "failed", error=str(error))

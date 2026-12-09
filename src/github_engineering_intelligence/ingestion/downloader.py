"""GH Archive HTTP download with retries (ported from the legacy downloader).

4 attempts with 2/4/8 s backoff. 404 -> ArchiveUnavailableError (not retried). 429, 5xx,
connection errors, timeouts, truncated bodies and corrupt archives are retried; other 4xx
are raised. Downloads go to ``<dest>.part`` and are atomically moved into place.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import requests

from github_engineering_intelligence.ingestion.archive import (
    ArchiveUnavailableError,
    CorruptedArchiveError,
    validate_archive,
)
from github_engineering_intelligence.timeutil import require_full_hour

BASE_URL = "https://data.gharchive.org"
MAX_ATTEMPTS = 4
RETRY_DELAY = 2
TIMEOUT_SECONDS = 60
CHUNK_SIZE = 1024 * 1024

RETRYABLE_ERRORS = (
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.ChunkedEncodingError,
    CorruptedArchiveError,
)


def archive_filename(hour: datetime) -> str:
    """GH Archive file name; the hour is not zero-padded (e.g. ``2026-11-01-0.json.gz``)."""
    hour = require_full_hour(hour)
    return f"{hour:%Y-%m-%d}-{hour.hour}.json.gz"


def source_url(hour: datetime) -> str:
    return f"{BASE_URL}/{archive_filename(hour)}"


def _download_once(url: str, dest: Path, session) -> Path:
    temporary = dest.with_name(dest.name + ".part")
    get = session.get if session is not None else requests.get
    try:
        with get(url, stream=True, timeout=TIMEOUT_SECONDS) as response:
            response.raise_for_status()
            with temporary.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    if chunk:
                        handle.write(chunk)
        # Integrity only (gzip + non-empty); the JSON-lines ratio is checked by the caller.
        result = validate_archive(temporary, min_valid_line_ratio=1e-9)
        if not result.ok and result.reason in ("corrupt_gzip", "empty", "missing_file"):
            raise CorruptedArchiveError(f"downloaded archive is invalid: {result.reason}")
        temporary.replace(dest)
        return dest
    finally:
        temporary.unlink(missing_ok=True)


def download_to(
    hour: datetime,
    dest: Path,
    *,
    session=None,
    sleep: Callable[[float], None] = time.sleep,
) -> Path:
    url = source_url(hour)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return _download_once(url, dest, session)
        except requests.exceptions.HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            if status == 404:
                raise ArchiveUnavailableError(f"archive unavailable: {url}") from error
            if status is None or (status != 429 and not 500 <= status <= 599):
                raise
            if attempt == MAX_ATTEMPTS:
                raise
        except RETRYABLE_ERRORS:
            if attempt == MAX_ATTEMPTS:
                raise
        sleep(RETRY_DELAY * (2 ** (attempt - 1)))
    raise RuntimeError("retry loop exited unexpectedly")

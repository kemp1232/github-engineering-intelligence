import gzip
from datetime import datetime

import pytest
import requests
from helpers.bronze_factory import make_event, write_archive
from helpers.fakes import FakeResponse, FakeSession

from github_engineering_intelligence.ingestion import downloader
from github_engineering_intelligence.ingestion.archive import (
    ArchiveUnavailableError,
    CorruptedArchiveError,
    validate_archive,
)

HOUR = datetime(2026, 11, 1, 0)
VALID = gzip.compress(b'{"id": "123"}\n')


# ----------------------------------------------------------------- validation (ported 4)
def test_valid_archive(tmp_path):
    archive = tmp_path / "valid.json.gz"
    with gzip.open(archive, "wb") as file:
        file.write(b'{"id": "123"}\n')
    result = validate_archive(archive)
    assert result.ok is True and result.line_count == 1 and result.invalid_lines == 0


def test_corrupted_archive(tmp_path):
    archive = tmp_path / "corrupted.json.gz"
    archive.write_bytes(b"invalid gzip data")
    result = validate_archive(archive)
    assert result.ok is False and result.reason == "corrupt_gzip"


def test_empty_archive(tmp_path):
    archive = tmp_path / "empty.json.gz"
    with gzip.open(archive, "wb"):
        pass
    result = validate_archive(archive)
    assert result.ok is False and result.reason == "empty"


def test_missing_archive(tmp_path):
    assert validate_archive(tmp_path / "missing.json.gz").ok is False


def test_non_json_lines_rejected_above_ratio(tmp_path):
    lines = [make_event() for _ in range(5)] + ["not json", "[1, 2]", '"str"']
    archive = write_archive(tmp_path / "a.json.gz", lines)
    result = validate_archive(archive, min_valid_line_ratio=0.99)
    assert result.ok is False and result.reason == "invalid_json_ratio"
    assert result.invalid_lines == 3


def test_isolated_bad_line_accepted(tmp_path):
    lines = [make_event() for _ in range(199)] + ["{broken"] + [""]
    archive = write_archive(tmp_path / "a.json.gz", lines)
    result = validate_archive(archive, min_valid_line_ratio=0.99)
    assert result.ok is True and result.invalid_lines == 1 and result.line_count == 201


# ----------------------------------------------------------------- download (ported 4 + new)
def test_archive_filename_unpadded_hour():
    assert downloader.archive_filename(datetime(2026, 11, 1, 5)) == "2026-11-01-5.json.gz"
    assert downloader.source_url(HOUR) == "https://data.gharchive.org/2026-11-01-0.json.gz"


def test_successful_download(tmp_path):
    session = FakeSession([FakeResponse(200, body=VALID)])
    dest = tmp_path / "bronze" / "2026-11-01-0.json.gz"
    path = downloader.download_to(HOUR, dest, session=session, sleep=lambda s: None)
    assert path.read_bytes() == VALID
    assert session.requests[0]["url"] == "https://data.gharchive.org/2026-11-01-0.json.gz"
    assert session.requests[0]["stream"] is True
    assert not list(dest.parent.glob("*.part"))


def test_retries_backoff_2_4_8(tmp_path):
    sleeps = []
    session = FakeSession(
        [
            requests.exceptions.ConnectionError("refused"),
            requests.exceptions.Timeout("slow"),
            FakeResponse(200, body=b"not gzip"),  # corrupt: retried
            FakeResponse(200, body=VALID),
        ]
    )
    path = downloader.download_to(
        HOUR, tmp_path / "a.json.gz", session=session, sleep=sleeps.append
    )
    assert sleeps == [2, 4, 8]
    assert path.read_bytes() == VALID


def test_retry_exhaustion(tmp_path):
    sleeps = []
    session = FakeSession([requests.exceptions.ConnectionError("refused")] * 4)
    with pytest.raises(requests.exceptions.ConnectionError):
        downloader.download_to(HOUR, tmp_path / "a.json.gz", session=session, sleep=sleeps.append)
    assert len(session.requests) == 4
    assert sleeps == [2, 4, 8]
    assert not list(tmp_path.glob("*.part"))


def test_corrupt_exhaustion_raises(tmp_path):
    session = FakeSession([FakeResponse(200, body=b"junk")] * 4)
    with pytest.raises(CorruptedArchiveError):
        downloader.download_to(HOUR, tmp_path / "a.json.gz", session=session, sleep=lambda s: None)
    assert not (tmp_path / "a.json.gz").exists()


def test_404_unavailable(tmp_path):
    sleeps = []
    session = FakeSession([FakeResponse(404)])
    with pytest.raises(ArchiveUnavailableError):
        downloader.download_to(HOUR, tmp_path / "a.json.gz", session=session, sleep=sleeps.append)
    assert len(session.requests) == 1 and sleeps == []


def test_429_and_503_retried(tmp_path):
    sleeps = []
    session = FakeSession([FakeResponse(429), FakeResponse(503), FakeResponse(200, body=VALID)])
    downloader.download_to(HOUR, tmp_path / "a.json.gz", session=session, sleep=sleeps.append)
    assert sleeps == [2, 4] and len(session.requests) == 3


def test_403_not_retried(tmp_path):
    sleeps = []
    session = FakeSession([FakeResponse(403)])
    with pytest.raises(requests.exceptions.HTTPError):
        downloader.download_to(HOUR, tmp_path / "a.json.gz", session=session, sleep=sleeps.append)
    assert len(session.requests) == 1 and sleeps == []


def test_chunked_encoding_error_retried(tmp_path):
    sleeps = []
    session = FakeSession(
        [
            FakeResponse(200, raise_on_iter=requests.exceptions.ChunkedEncodingError("cut")),
            FakeResponse(200, body=VALID),
        ]
    )
    downloader.download_to(HOUR, tmp_path / "a.json.gz", session=session, sleep=sleeps.append)
    assert sleeps == [2]

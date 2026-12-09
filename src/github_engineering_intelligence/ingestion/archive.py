"""Archive validation: gzip integrity, non-empty, JSON lines (one object per line).

An archive is rejected when fewer than ``min_valid_line_ratio`` of its non-blank lines are
JSON objects. Isolated bad lines are accepted here and quarantined in Silver as
``malformed_json`` (legacy quality rule).
"""

from __future__ import annotations

import gzip
import json
import zlib
from dataclasses import dataclass
from pathlib import Path

from github_engineering_intelligence.storage.base import sha256_path


class ArchiveUnavailableError(Exception):
    """The archive does not exist at the source (HTTP 404 / file absent)."""


class CorruptedArchiveError(Exception):
    """The archive is not a valid gzip JSON-lines file."""


@dataclass(frozen=True)
class ArchiveValidation:
    ok: bool
    line_count: int
    invalid_lines: int
    reason: str | None = None


def validate_archive(path: Path, *, min_valid_line_ratio: float = 0.99) -> ArchiveValidation:
    path = Path(path)
    if not path.is_file():
        return ArchiveValidation(False, 0, 0, "missing_file")
    line_count = 0
    non_blank = 0
    invalid = 0
    try:
        with gzip.open(path, "rb") as handle:
            for line in handle:
                line_count += 1
                if not line.strip():
                    continue
                non_blank += 1
                try:
                    value = json.loads(line)
                except ValueError:
                    invalid += 1
                    continue
                if not isinstance(value, dict):
                    invalid += 1
    except (OSError, EOFError, zlib.error):
        return ArchiveValidation(False, line_count, invalid, "corrupt_gzip")
    if non_blank == 0:
        return ArchiveValidation(False, line_count, invalid, "empty")
    if (non_blank - invalid) / non_blank < min_valid_line_ratio:
        return ArchiveValidation(False, line_count, invalid, "invalid_json_ratio")
    return ArchiveValidation(True, line_count, invalid, None)


def sha256_file(path: Path) -> str:
    return sha256_path(path)

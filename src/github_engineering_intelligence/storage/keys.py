"""Object key scheme (plan section 3.3). Every key written by the pipeline is built here."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from github_engineering_intelligence.storage.base import InvalidKeyError
from github_engineering_intelligence.timeutil import require_full_hour, to_naive_utc

KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9=._/-]*$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
DATASET_RE = re.compile(r"^[a-z0-9_]{1,64}$")
VERSION_ID_RE = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$")
MAX_KEY_LENGTH = 512

CURRENT_POINTER_KEY = "gold/current.json"


def validate_key(key: str) -> str:
    if not isinstance(key, str) or not key:
        raise InvalidKeyError("object key must be a non-empty string")
    if len(key) > MAX_KEY_LENGTH:
        raise InvalidKeyError(f"object key longer than {MAX_KEY_LENGTH} characters")
    if not KEY_RE.match(key):
        raise InvalidKeyError(f"object key has invalid characters: {key!r}")
    if ".." in key or "//" in key or key.endswith("/"):
        raise InvalidKeyError(f"object key is not a canonical path: {key!r}")
    return key


def validate_prefix(prefix: str) -> str:
    if prefix == "":
        return prefix
    probe = prefix + "x" if prefix.endswith("/") else prefix
    validate_key(probe)
    return prefix


def _sha(value: str) -> str:
    if not SHA_RE.match(value):
        raise InvalidKeyError(f"expected a sha256 hex digest, got {value!r}")
    return value


def bronze_key(hour: datetime) -> str:
    hour = require_full_hour(hour)
    return f"bronze/year={hour:%Y}/month={hour:%m}/day={hour:%d}/hour={hour:%H}/events.json.gz"


def silver_partition_key(event_date: date, sha: str) -> str:
    return f"silver/events/event_date={event_date.isoformat()}/{_sha(sha)}.parquet"


def silver_duplicates_key(event_date: date, sha: str) -> str:
    return f"silver/duplicates/event_date={event_date.isoformat()}/{_sha(sha)}.parquet"


def quarantine_key(hour: datetime, sha: str) -> str:
    hour = require_full_hour(hour)
    return f"silver/quarantine/archive_hour={hour:%Y-%m-%dT%H}/{_sha(sha)}.parquet"


def gold_object_key(dataset: str, sha: str, ext: Literal["parquet", "json"]) -> str:
    if not DATASET_RE.match(dataset):
        raise InvalidKeyError(f"invalid dataset name {dataset!r}")
    if ext not in ("parquet", "json"):
        raise InvalidKeyError(f"invalid extension {ext!r}")
    return f"gold/objects/{dataset}/{_sha(sha)}.{ext}"


def snapshot_manifest_key(version_id: str) -> str:
    if not VERSION_ID_RE.match(version_id):
        raise InvalidKeyError(f"invalid version id {version_id!r}")
    return f"gold/snapshots/{version_id}/manifest.json"


def new_version_id(now: datetime, manifest_digest: str) -> str:
    digest = _sha(manifest_digest)
    return f"{to_naive_utc(now):%Y%m%dT%H%M%SZ}-{digest[:8]}"

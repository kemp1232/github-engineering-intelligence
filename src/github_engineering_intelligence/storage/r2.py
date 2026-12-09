"""Cloudflare R2 object store over the S3-compatible API (boto3).

Conditional writes use ``IfNoneMatch='*'`` and ``IfMatch=<etag>``. Every PUT carries
``ContentMD5`` (R2 verifies it) and the sha256 of the content in user metadata, which
HEAD returns so uploads can be verified without downloading them.
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from github_engineering_intelligence.storage.base import (
    CHUNK_SIZE,
    ObjectInfo,
    ObjectNotFoundError,
    PreconditionFailedError,
    StorageError,
)
from github_engineering_intelligence.storage.keys import validate_key, validate_prefix

PRECONDITION_CODES = {"PreconditionFailed", "ConditionalRequestConflict", "412", "409"}
NOT_FOUND_CODES = {"NoSuchKey", "NotFound", "404"}


def client_kwargs(account_id: str, access_key_id: str, secret_access_key: str) -> dict[str, Any]:
    """Arguments for ``boto3.client('s3', ...)`` targeting R2."""
    from botocore.config import Config

    return {
        "service_name": "s3",
        "endpoint_url": f"https://{account_id}.r2.cloudflarestorage.com",
        "aws_access_key_id": access_key_id,
        "aws_secret_access_key": secret_access_key,
        "region_name": "auto",
        "config": Config(
            signature_version="s3v4",
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 5, "mode": "standard"},
        ),
    }


def _error_code(error: Exception) -> tuple[str, int | None]:
    response = getattr(error, "response", None) or {}
    code = str(response.get("Error", {}).get("Code", ""))
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code, status


def _is_client_error(error: Exception) -> bool:
    return hasattr(error, "response") and isinstance(getattr(error, "response", None), dict)


def _digests(data: bytes | Path) -> tuple[str, str, int]:
    md5 = hashlib.md5(usedforsecurity=False)
    sha = hashlib.sha256()
    size = 0
    if isinstance(data, bytes | bytearray | memoryview):
        payload = bytes(data)
        md5.update(payload)
        sha.update(payload)
        size = len(payload)
    else:
        with Path(data).open("rb") as handle:
            while chunk := handle.read(CHUNK_SIZE):
                md5.update(chunk)
                sha.update(chunk)
                size += len(chunk)
    return base64.b64encode(md5.digest()).decode("ascii"), sha.hexdigest(), size


def _quote(etag: str) -> str:
    etag = etag.strip()
    return etag if etag.startswith('"') else f'"{etag}"'


class R2ObjectStore:
    def __init__(self, client: Any, bucket: str) -> None:
        if not bucket:
            raise ValueError("R2 bucket name is required")
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_settings(cls, settings) -> R2ObjectStore:
        import boto3

        missing = [
            name
            for name, value in (
                ("R2_ACCOUNT_ID", settings.r2_account_id),
                ("R2_ACCESS_KEY_ID", settings.r2_access_key_id),
                ("R2_SECRET_ACCESS_KEY", settings.r2_secret_access_key),
                ("R2_BUCKET", settings.r2_bucket),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"R2 store requires: {', '.join(missing)}")
        client = boto3.client(
            **client_kwargs(
                settings.r2_account_id, settings.r2_access_key_id, settings.r2_secret_access_key
            )
        )
        return cls(client, settings.r2_bucket)

    # ------------------------------------------------------------------ writes
    def _put(
        self,
        key: str,
        data: bytes | Path,
        content_type: str,
        metadata: Mapping[str, str] | None,
        conditions: Mapping[str, str],
    ) -> ObjectInfo:
        validate_key(key)
        md5_b64, sha, size = _digests(data)
        user_meta = {str(k).lower(): str(v) for k, v in (metadata or {}).items()}
        user_meta["sha256"] = sha
        handle = None
        try:
            body: Any
            if isinstance(data, bytes | bytearray | memoryview):
                body = bytes(data)
            else:
                handle = Path(data).open("rb")
                body = handle
            try:
                response = self.client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=body,
                    ContentType=content_type,
                    ContentLength=size,
                    ContentMD5=md5_b64,
                    Metadata=user_meta,
                    **conditions,
                )
            except Exception as error:
                if not _is_client_error(error):
                    raise
                code, status = _error_code(error)
                if conditions and (
                    code in PRECONDITION_CODES
                    or status in (409, 412)
                    or ("IfMatch" in conditions and (code in NOT_FOUND_CODES or status == 404))
                ):
                    raise PreconditionFailedError(f"{key}: {code or status}") from error
                raise StorageError(f"put {key} failed: {code or status}") from error
        finally:
            if handle is not None:
                handle.close()
        return ObjectInfo(
            key=key,
            size=size,
            etag=str(response.get("ETag", "")).strip('"'),
            sha256=sha,
            last_modified=datetime.now(UTC).replace(tzinfo=None, microsecond=0),
            metadata=user_meta,
        )

    def put(self, key, data, *, content_type="application/octet-stream", metadata=None):
        return self._put(key, data, content_type, metadata, {})

    def put_if_absent(self, key, data, *, content_type="application/octet-stream", metadata=None):
        return self._put(key, data, content_type, metadata, {"IfNoneMatch": "*"})

    def put_if_match(
        self, key, data, etag, *, content_type="application/octet-stream", metadata=None
    ):
        return self._put(key, data, content_type, metadata, {"IfMatch": _quote(etag)})

    # ------------------------------------------------------------------ reads
    def get(self, key: str) -> bytes:
        validate_key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if _is_client_error(error):
                code, status = _error_code(error)
                if code in NOT_FOUND_CODES or status == 404:
                    raise ObjectNotFoundError(key) from error
                raise StorageError(f"get {key} failed: {code or status}") from error
            raise
        return response["Body"].read()

    def get_to_file(self, key: str, path: Path) -> ObjectInfo:
        info = self.head(key)
        if info is None:
            raise ObjectNotFoundError(key)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".part")
        try:
            temp.write_bytes(self.get(key))
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return info

    def head(self, key: str) -> ObjectInfo | None:
        validate_key(key)
        try:
            response = self.client.head_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if _is_client_error(error):
                code, status = _error_code(error)
                if code in NOT_FOUND_CODES or status == 404:
                    return None
                raise StorageError(f"head {key} failed: {code or status}") from error
            raise
        metadata = {str(k).lower(): str(v) for k, v in (response.get("Metadata") or {}).items()}
        modified = response.get("LastModified")
        if isinstance(modified, datetime) and modified.tzinfo is not None:
            modified = modified.astimezone(UTC).replace(tzinfo=None)
        return ObjectInfo(
            key=key,
            size=int(response["ContentLength"]),
            etag=str(response.get("ETag", "")).strip('"'),
            sha256=metadata.get("sha256"),
            last_modified=modified or datetime(1970, 1, 1),
            metadata=metadata,
        )

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        validate_prefix(prefix)
        token = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix, "MaxKeys": 1000}
            if token:
                kwargs["ContinuationToken"] = token
            response = self.client.list_objects_v2(**kwargs)
            for item in response.get("Contents", []) or []:
                modified = item.get("LastModified")
                if isinstance(modified, datetime) and modified.tzinfo is not None:
                    modified = modified.astimezone(UTC).replace(tzinfo=None)
                yield ObjectInfo(
                    key=item["Key"],
                    size=int(item["Size"]),
                    etag=str(item.get("ETag", "")).strip('"'),
                    sha256=None,
                    last_modified=modified or datetime(1970, 1, 1),
                    metadata={},
                )
            if not response.get("IsTruncated"):
                break
            token = response.get("NextContinuationToken")
            if not token:
                raise StorageError("list_objects_v2 truncated without continuation token")

    def delete(self, key: str) -> None:
        validate_key(key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if _is_client_error(error):
                code, status = _error_code(error)
                if code in NOT_FOUND_CODES or status == 404:
                    return
                raise StorageError(f"delete {key} failed: {code or status}") from error
            raise

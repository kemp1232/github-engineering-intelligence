"""In-memory fakes: an S3 client stub (for R2ObjectStore) and a requests session."""

from __future__ import annotations

import base64
import hashlib
import io
from datetime import UTC, datetime
from typing import Any

import requests
from botocore.exceptions import ClientError


def client_error(code: str, status: int, operation: str = "PutObject") -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": code}, "ResponseMetadata": {"HTTPStatusCode": status}},
        operation,
    )


class StubS3Client:
    """Implements the subset of the boto3 S3 client used by R2ObjectStore.

    Records every call in ``calls`` and enforces IfNoneMatch / IfMatch / ContentMD5 like R2.
    """

    def __init__(self, page_size: int = 1000) -> None:
        self.objects: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.page_size = page_size
        self.fail_next: ClientError | None = None

    def _maybe_fail(self) -> None:
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error

    def put_object(self, **kwargs: Any) -> dict:
        self.calls.append(("put_object", kwargs))
        self._maybe_fail()
        body = kwargs["Body"]
        data = body if isinstance(body, bytes) else body.read()
        key = kwargs["Key"]
        if "ContentMD5" in kwargs:
            digest = base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode()
            if digest != kwargs["ContentMD5"]:
                raise client_error("BadDigest", 400)
        existing = self.objects.get(key)
        if kwargs.get("IfNoneMatch") == "*" and existing is not None:
            raise client_error("PreconditionFailed", 412)
        if "IfMatch" in kwargs:
            if existing is None:
                raise client_error("NoSuchKey", 404)
            if f'"{existing["etag"]}"' != kwargs["IfMatch"]:
                raise client_error("PreconditionFailed", 412)
        etag = hashlib.md5(data, usedforsecurity=False).hexdigest()
        self.objects[key] = {
            "data": data,
            "etag": etag,
            "metadata": dict(kwargs.get("Metadata") or {}),
            "modified": datetime(2026, 12, 1, tzinfo=UTC),
        }
        return {"ETag": f'"{etag}"'}

    def head_object(self, **kwargs: Any) -> dict:
        self.calls.append(("head_object", kwargs))
        self._maybe_fail()
        obj = self.objects.get(kwargs["Key"])
        if obj is None:
            raise client_error("404", 404, "HeadObject")
        return {
            "ContentLength": len(obj["data"]),
            "ETag": f'"{obj["etag"]}"',
            "Metadata": obj["metadata"],
            "LastModified": obj["modified"],
        }

    def get_object(self, **kwargs: Any) -> dict:
        self.calls.append(("get_object", kwargs))
        self._maybe_fail()
        obj = self.objects.get(kwargs["Key"])
        if obj is None:
            raise client_error("NoSuchKey", 404, "GetObject")
        return {"Body": io.BytesIO(obj["data"]), "ContentLength": len(obj["data"])}

    def list_objects_v2(self, **kwargs: Any) -> dict:
        self.calls.append(("list_objects_v2", kwargs))
        keys = sorted(k for k in self.objects if k.startswith(kwargs.get("Prefix", "")))
        start = int(kwargs.get("ContinuationToken") or 0)
        page = keys[start : start + self.page_size]
        truncated = start + self.page_size < len(keys)
        response: dict[str, Any] = {
            "Contents": [
                {
                    "Key": k,
                    "Size": len(self.objects[k]["data"]),
                    "ETag": f'"{self.objects[k]["etag"]}"',
                    "LastModified": self.objects[k]["modified"],
                }
                for k in page
            ],
            "IsTruncated": truncated,
        }
        if truncated:
            response["NextContinuationToken"] = str(start + self.page_size)
        return response

    def delete_object(self, **kwargs: Any) -> dict:
        self.calls.append(("delete_object", kwargs))
        self.objects.pop(kwargs["Key"], None)
        return {}


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        *,
        body: bytes = b"",
        json_body: Any = None,
        raise_on_iter: Exception | None = None,
    ) -> None:
        self.status_code = status_code
        self.body = body
        self.json_body = json_body
        self.raise_on_iter = raise_on_iter

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)

    def iter_content(self, chunk_size: int = 1024):
        if self.raise_on_iter is not None:
            raise self.raise_on_iter
        for start in range(0, len(self.body), chunk_size):
            yield self.body[start : start + chunk_size]

    def json(self) -> Any:
        if self.json_body is None:
            raise ValueError("no JSON body")
        return self.json_body


class FakeSession:
    """Returns queued responses (or raises queued exceptions) and records requests."""

    def __init__(self, responses: list[FakeResponse | Exception]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def _next(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError("FakeSession ran out of responses")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._next("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._next("POST", url, **kwargs)

"""SQL executors: SQLite (local dev, tests) and Cloudflare D1 over its REST API.

Both expose the same three calls. ``batch`` is atomic: SQLite wraps it in a transaction and
D1 executes a ``batch`` body as a single implicit transaction.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, Protocol

import requests
from urllib3.exceptions import NewConnectionError

D1_MAX_PARAMS = 100
D1_API_BASE = "https://api.cloudflare.com/client/v4"


class SqlExecutor(Protocol):
    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]: ...

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int: ...

    def batch(self, statements: Sequence[tuple[str, Sequence[Any]]]) -> list[int]: ...


def chunk_params(values: Sequence[Any], size: int = D1_MAX_PARAMS) -> Iterator[list[Any]]:
    """Split values so a statement built from one chunk stays within D1's bound-param limit."""
    if size < 1:
        raise ValueError("chunk size must be >= 1")
    for start in range(0, len(values), size):
        yield list(values[start : start + size])


class SqliteExecutor:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._conn.execute("PRAGMA foreign_keys = OFF")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        if str(path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")

    def query(self, sql, params=()):
        with self._lock:
            cursor = self._conn.execute(sql, tuple(params))
            return [dict(row) for row in cursor.fetchall()]

    def execute(self, sql, params=()):
        with self._lock:
            return self._conn.execute(sql, tuple(params)).rowcount

    def batch(self, statements):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                changes = [self._conn.execute(sql, tuple(p)).rowcount for sql, p in statements]
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")
            return changes

    def executescript(self, script: str) -> None:
        """Run a multi-statement script atomically (used by the migration runner)."""
        with self._lock:
            try:
                self._conn.executescript(f"BEGIN IMMEDIATE;\n{script}\nCOMMIT;")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

    def close(self) -> None:
        self._conn.close()


class D1ApiError(Exception):
    pass


RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# Statuses that mean the request was rejected before any SQL ran (rate limiting).
NOT_EXECUTED_STATUS = {429}


def _not_sent(error: Exception) -> bool:
    """True when the request provably never reached D1 (no TCP connection was made)."""
    if isinstance(error, requests.ConnectTimeout):
        return True
    if isinstance(error, requests.ConnectionError):
        cause = error.args[0] if error.args else None
        return isinstance(getattr(cause, "reason", cause), NewConnectionError)
    return False


class D1HttpExecutor:
    """Cloudflare D1 REST executor.

    ``POST /accounts/{account_id}/d1/database/{database_id}/query`` with a Bearer API token.
    Single statements send ``{"sql", "params"}``; batches send ``{"batch": [...]}``.
    Reads (``query``) are retried on 429/5xx and connection errors with 1s/2s/4s backoff.
    Writes (``execute``/``batch``) may already have committed when the response is lost, and
    most metadata writes are not safe to replay, so they are retried only when the request
    provably did not run (429, or no connection could be opened). A timeout or 5xx after the
    request was sent fails the call; the caller's run then fails and the next run recovers.
    """

    def __init__(
        self,
        account_id: str,
        database_id: str,
        api_token: str,
        *,
        session: requests.Session | None = None,
        timeout: float = 30,
        max_attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not (account_id and database_id and api_token):
            raise ValueError("D1 executor requires account id, database id and API token")
        self.url = f"{D1_API_BASE}/accounts/{account_id}/d1/database/{database_id}/query"
        self._token = api_token
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.sleep = sleep

    def __repr__(self) -> str:
        return f"D1HttpExecutor(url={self.url!r})"

    @staticmethod
    def _statement(sql: str, params: Sequence[Any]) -> dict[str, Any]:
        params = list(params)
        if len(params) > D1_MAX_PARAMS:
            raise ValueError(
                f"statement has {len(params)} bound parameters; D1 allows {D1_MAX_PARAMS} "
                "(split it with chunk_params)"
            )
        return {"sql": sql, "params": params}

    def _post(self, body: dict[str, Any], *, idempotent: bool) -> list[dict[str, Any]]:
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self.session.post(
                    self.url, json=body, headers=headers, timeout=self.timeout
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                last_error = error
                retry = idempotent or _not_sent(error)
            else:
                if response.status_code in RETRYABLE_STATUS:
                    last_error = D1ApiError(f"D1 HTTP {response.status_code}")
                    retry = idempotent or response.status_code in NOT_EXECUTED_STATUS
                else:
                    return self._parse(response)
            if not retry:
                raise D1ApiError(
                    f"D1 write outcome unknown (not retried, it may have committed): {last_error}"
                )
            if attempt < self.max_attempts:
                self.sleep(2 ** (attempt - 1))
        raise D1ApiError(f"D1 request failed after {self.max_attempts} attempts: {last_error}")

    @staticmethod
    def _parse(response: Any) -> list[dict[str, Any]]:
        try:
            payload = response.json()
        except ValueError as error:
            raise D1ApiError(f"D1 HTTP {response.status_code}: invalid JSON response") from error
        if response.status_code >= 400 or not payload.get("success", False):
            errors = payload.get("errors") or []
            message = "; ".join(str(e.get("message", e)) for e in errors) or "unknown error"
            raise D1ApiError(f"D1 HTTP {response.status_code}: {message}")
        results = payload.get("result") or []
        for item in results:
            if not item.get("success", True):
                raise D1ApiError(f"D1 statement failed: {item.get('error', item)}")
        return results

    def query(self, sql, params=()):
        results = self._post(self._statement(sql, params), idempotent=True)
        return list(results[0].get("results") or []) if results else []

    def execute(self, sql, params=()):
        results = self._post(self._statement(sql, params), idempotent=False)
        return int((results[0].get("meta") or {}).get("changes") or 0) if results else 0

    def batch(self, statements):
        if not statements:
            return []
        body = {"batch": [self._statement(sql, params) for sql, params in statements]}
        results = self._post(body, idempotent=False)
        if len(results) != len(statements):
            raise D1ApiError(
                f"D1 batch returned {len(results)} results for {len(statements)} statements"
            )
        return [int((item.get("meta") or {}).get("changes") or 0) for item in results]

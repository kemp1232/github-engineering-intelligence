import pytest
import requests
from helpers.fakes import FakeResponse, FakeSession
from urllib3.exceptions import MaxRetryError, NewConnectionError

from github_engineering_intelligence.metadata.executor import (
    D1ApiError,
    D1HttpExecutor,
    chunk_params,
)
from github_engineering_intelligence.metadata.models import PublicationRecord
from github_engineering_intelligence.metadata.store import MetadataStore

URL = "https://api.cloudflare.com/client/v4/accounts/acct/d1/database/db-uuid/query"


def ok(results, changes=0):
    return FakeResponse(
        200,
        json_body={
            "success": True,
            "errors": [],
            "result": [{"success": True, "results": results, "meta": {"changes": changes}}],
        },
    )


def make(responses, sleeps=None):
    session = FakeSession(responses)
    recorded = [] if sleeps is None else sleeps
    executor = D1HttpExecutor(
        "acct", "db-uuid", "secret-token", session=session, sleep=recorded.append
    )
    return executor, session, recorded


def test_query_request_shape_and_auth_header():
    executor, session, _ = make([ok([{"a": 1}])])
    executor.query("SELECT ? AS a", [1])
    request = session.requests[0]
    assert request["method"] == "POST"
    assert request["url"] == URL
    assert request["headers"]["Authorization"] == "Bearer secret-token"
    assert request["json"] == {"sql": "SELECT ? AS a", "params": [1]}
    assert request["timeout"] == 30
    assert "secret-token" not in repr(executor)


def test_parses_results_and_changes():
    executor, _, _ = make([ok([{"a": 1}, {"a": 2}]), ok([], changes=3)])
    assert executor.query("SELECT a FROM t") == [{"a": 1}, {"a": 2}]
    assert executor.execute("UPDATE t SET a = 1") == 3


def test_batch_request():
    body = {
        "success": True,
        "result": [
            {"success": True, "results": [], "meta": {"changes": 1}},
            {"success": True, "results": [], "meta": {"changes": 2}},
        ],
    }
    executor, session, _ = make([FakeResponse(200, json_body=body)])
    changes = executor.batch([("INSERT INTO t VALUES (?)", [1]), ("UPDATE t SET a = ?", [2])])
    assert changes == [1, 2]
    assert session.requests[0]["json"] == {
        "batch": [
            {"sql": "INSERT INTO t VALUES (?)", "params": [1]},
            {"sql": "UPDATE t SET a = ?", "params": [2]},
        ]
    }


def test_retries_429_5xx_then_succeeds():
    executor, session, sleeps = make(
        [FakeResponse(429, json_body={}), FakeResponse(503, json_body={}), ok([{"x": 1}])]
    )
    assert executor.query("SELECT 1 AS x") == [{"x": 1}]
    assert sleeps == [1, 2]
    assert len(session.requests) == 3


def test_retries_connection_error_then_exhausts():
    executor, session, sleeps = make([requests.ConnectionError("down")] * 3)
    with pytest.raises(D1ApiError):
        executor.query("SELECT 1")
    assert sleeps == [1, 2]


def test_raises_on_success_false():
    body = {"success": False, "errors": [{"code": 7500, "message": "no such table: t"}]}
    executor, _, _ = make([FakeResponse(200, json_body=body)])
    with pytest.raises(D1ApiError, match="no such table"):
        executor.query("SELECT * FROM t")


def test_no_retry_on_400():
    body = {"success": False, "errors": [{"message": "bad request"}]}
    executor, session, sleeps = make([FakeResponse(400, json_body=body)])
    with pytest.raises(D1ApiError):
        executor.execute("BROKEN")
    assert len(session.requests) == 1 and sleeps == []


def test_chunks_over_100_params():
    values = list(range(250))
    chunks = list(chunk_params(values))
    assert [len(c) for c in chunks] == [100, 100, 50]
    assert [v for c in chunks for v in c] == values

    executor, session, _ = make([])
    with pytest.raises(ValueError, match="bound parameters"):
        executor.execute("SELECT 1 WHERE a IN (" + ",".join("?" * 101) + ")", list(range(101)))
    assert session.requests == []


def _refused():
    reason = NewConnectionError(None, "connection refused")
    return requests.ConnectionError(MaxRetryError(None, URL, reason=reason))


@pytest.mark.parametrize(
    "failure",
    [
        requests.ReadTimeout("read timed out"),
        requests.ConnectionError("connection reset by peer"),
        FakeResponse(500, json_body={}),
        FakeResponse(503, json_body={}),
    ],
)
@pytest.mark.parametrize("call", ["execute", "batch"])
def test_writes_not_retried_after_ambiguous_failure(failure, call):
    executor, session, sleeps = make([failure, ok([], changes=1)])
    with pytest.raises(D1ApiError, match="outcome unknown"):
        if call == "execute":
            executor.execute("INSERT INTO t VALUES (1)")
        else:
            executor.batch([("INSERT INTO t VALUES (1)", [])])
    assert len(session.requests) == 1 and sleeps == []


@pytest.mark.parametrize(
    "failure",
    [
        _refused,
        lambda: requests.ConnectTimeout("connect timed out"),
        lambda: FakeResponse(429, json_body={}),
    ],
)
def test_writes_retried_when_request_never_ran(failure):
    executor, session, sleeps = make([failure(), ok([], changes=1)])
    assert executor.execute("INSERT INTO t VALUES (1)") == 1
    assert len(session.requests) == 2 and sleeps == [1]


def test_reads_retried_after_read_timeout():
    executor, session, sleeps = make([requests.ReadTimeout("slow"), ok([{"x": 1}])])
    assert executor.query("SELECT 1 AS x") == [{"x": 1}]
    assert len(session.requests) == 2 and sleeps == [1]


class LostResponseSession:
    """Runs each D1 request on SQLite (it commits) and then drops the response once."""

    def __init__(self, sqlite):
        self.sqlite = sqlite
        self.lose_next = False
        self.posts = 0

    def post(self, url, json, **_):
        self.posts += 1
        if "batch" in json:
            stmts = [(s["sql"], s["params"]) for s in json["batch"]]
            changes = self.sqlite.batch(stmts)
            results = [{"success": True, "results": [], "meta": {"changes": c}} for c in changes]
        elif json["sql"].lstrip().upper().startswith("SELECT"):
            rows = self.sqlite.query(json["sql"], json["params"])
            results = [{"success": True, "results": rows, "meta": {"changes": 0}}]
        else:
            changes = self.sqlite.execute(json["sql"], json["params"])
            results = [{"success": True, "results": [], "meta": {"changes": changes}}]
        if self.lose_next:
            self.lose_next = False
            raise requests.ReadTimeout("response lost after commit")
        return FakeResponse(200, json_body={"success": True, "result": results})


@pytest.fixture
def lossy(executor, clock):
    session = LostResponseSession(executor)
    d1 = D1HttpExecutor("acct", "db-uuid", "t", session=session, sleep=lambda _: None)
    return MetadataStore(d1, clock), session


def _arm(session):
    session.lose_next = True
    session.posts = 0


def test_committed_write_with_lost_response_is_not_replayed(lossy, meta):
    store, session = lossy

    _arm(session)
    with pytest.raises(D1ApiError, match="outcome unknown"):
        store.start_run("run-1", "manual", None)  # a replay would hit UNIQUE(run_id)
    assert session.posts == 1 and [r.run_id for r in meta.list_runs()] == ["run-1"]

    _arm(session)
    with pytest.raises(D1ApiError, match="outcome unknown"):
        store.finish_run("run-1", "succeeded", {})  # a replay would see changes == 0
    assert session.posts == 1 and meta.list_runs()[0].status == "succeeded"

    _arm(session)
    with pytest.raises(D1ApiError, match="outcome unknown"):
        store.begin_archive("2026-11-01T00:00:00Z", "u", "w1")  # replay -> ArchiveBusyError
    assert session.posts == 1
    record = meta.get_archive("2026-11-01T00:00:00Z")
    assert record.status == "processing" and record.attempt_count == 1

    meta.record_publication(
        PublicationRecord(
            version_id="v1",
            manifest_key="gold/snapshots/v1/manifest.json",
            manifest_sha256="a" * 64,
            status="staged",
            strategy="full_rebuild",
            created_at="2026-11-03T12:00:00Z",
            row_counts={},
            model_fingerprint="m",
            coverage_fingerprint="c",
        )
    )
    _arm(session)
    with pytest.raises(D1ApiError, match="outcome unknown"):
        store.set_publication_status("v1", "staged", "validated")  # replay -> False
    assert session.posts == 1 and meta.get_publication("v1").status == "validated"

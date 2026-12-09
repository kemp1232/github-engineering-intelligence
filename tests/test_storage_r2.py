import base64
import hashlib

import pytest
from helpers.fakes import StubS3Client, client_error

from github_engineering_intelligence.storage import r2 as r2_module
from github_engineering_intelligence.storage.base import (
    ObjectNotFoundError,
    PreconditionFailedError,
)
from github_engineering_intelligence.storage.r2 import R2ObjectStore, client_kwargs


@pytest.fixture
def stub():
    return StubS3Client()


@pytest.fixture
def r2(stub):
    return R2ObjectStore(stub, "gei-data")


def _puts(stub):
    return [kwargs for name, kwargs in stub.calls if name == "put_object"]


def test_put_sends_md5_and_sha_metadata(r2, stub, tmp_path):
    info = r2.put("bronze/a.json.gz", b"payload", metadata={"Source_URL": "https://x"})
    call = _puts(stub)[0]
    assert call["Bucket"] == "gei-data"
    assert call["ContentMD5"] == base64.b64encode(hashlib.md5(b"payload").digest()).decode()
    assert call["Metadata"]["sha256"] == hashlib.sha256(b"payload").hexdigest()
    assert call["Metadata"]["source_url"] == "https://x"
    assert call["ContentLength"] == 7
    assert "IfNoneMatch" not in call and "IfMatch" not in call
    assert info.sha256 == hashlib.sha256(b"payload").hexdigest()
    head = r2.head("bronze/a.json.gz")
    assert head.size == 7 and head.sha256 == info.sha256

    path = tmp_path / "f.bin"
    path.write_bytes(b"file body")
    r2.put("bronze/b", path)
    assert stub.objects["bronze/b"]["data"] == b"file body"


def test_put_if_absent_uses_if_none_match_star(r2, stub):
    r2.put_if_absent("gold/current.json", b"1")
    assert _puts(stub)[0]["IfNoneMatch"] == "*"
    with pytest.raises(PreconditionFailedError):
        r2.put_if_absent("gold/current.json", b"2")
    assert stub.objects["gold/current.json"]["data"] == b"1"


def test_put_if_match_passes_etag(r2, stub):
    first = r2.put("gold/current.json", b"1")
    r2.put_if_match("gold/current.json", b"2", first.etag)
    assert _puts(stub)[1]["IfMatch"] == f'"{first.etag}"'
    with pytest.raises(PreconditionFailedError):
        r2.put_if_match("gold/current.json", b"3", first.etag)
    with pytest.raises(PreconditionFailedError):
        r2.put_if_match("gold/other.json", b"3", first.etag)  # missing object


def test_precondition_412_maps(r2, stub):
    stub.fail_next = client_error("PreconditionFailed", 412)
    with pytest.raises(PreconditionFailedError):
        r2.put_if_absent("gold/x.json", b"1")


def test_conditional_conflict_409_maps(r2, stub):
    stub.fail_next = client_error("ConditionalRequestConflict", 409)
    with pytest.raises(PreconditionFailedError):
        r2.put_if_match("gold/x.json", b"1", "abc")


def test_head_404_none(r2):
    assert r2.head("bronze/missing") is None


def test_get_missing_raises(r2):
    with pytest.raises(ObjectNotFoundError):
        r2.get("bronze/missing")


def test_list_paginates_continuation_token(stub):
    stub.page_size = 2
    store = R2ObjectStore(stub, "gei-data")
    for index in range(5):
        store.put(f"silver/{index}", b"x")
    store.put("bronze/other", b"x")
    keys = [info.key for info in store.list("silver/")]
    assert keys == [f"silver/{i}" for i in range(5)]
    list_calls = [kwargs for name, kwargs in stub.calls if name == "list_objects_v2"]
    assert len(list_calls) == 3
    assert "ContinuationToken" not in list_calls[0]
    assert list_calls[1]["ContinuationToken"] == "2"


def test_client_config_checksum_when_required(monkeypatch):
    kwargs = client_kwargs("acct123", "key", "secret")
    assert kwargs["endpoint_url"] == "https://acct123.r2.cloudflarestorage.com"
    assert kwargs["region_name"] == "auto"
    config = kwargs["config"]
    assert config.request_checksum_calculation == "when_required"
    assert config.response_checksum_validation == "when_required"
    assert config.signature_version == "s3v4"
    assert config.retries == {"max_attempts": 5, "mode": "standard"}

    captured = {}

    class FakeBoto3:
        @staticmethod
        def client(**kw):
            captured.update(kw)
            return StubS3Client()

    monkeypatch.setitem(__import__("sys").modules, "boto3", FakeBoto3)

    class S:
        r2_account_id = "acct123"
        r2_access_key_id = "key"
        r2_secret_access_key = "secret"
        r2_bucket = "gei-data"

    store = r2_module.R2ObjectStore.from_settings(S)
    assert store.bucket == "gei-data"
    assert captured["service_name"] == "s3"


def test_delete_idempotent(r2, stub):
    r2.put("bronze/a", b"x")
    r2.delete("bronze/a")
    r2.delete("bronze/a")
    assert r2.head("bronze/a") is None

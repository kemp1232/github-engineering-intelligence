from datetime import datetime

import pytest
from helpers.bronze_factory import make_event

from github_engineering_intelligence.ops.failpoints import InjectedFailure
from github_engineering_intelligence.silver import builder
from github_engineering_intelligence.silver.builder import (
    CrossPartitionConflictError,
    RepairRequiresBronzeError,
    SilverResult,
)

D1_H22 = datetime(2026, 11, 1, 22)
D1_H23 = datetime(2026, 11, 1, 23)
D2_H0 = datetime(2026, 11, 2, 0)
D2_H1 = datetime(2026, 11, 2, 1)


def ev(event_id, at, login=None, **extra):
    return make_event(id=event_id, created_at=at, **{"actor.login": login or event_id}, **extra)


def test_new_archive_creates_partition(env):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z"), ev("b", "2026-11-01T22:02:00Z")])
    result = env.run()
    assert result.affected_dates == ["2026-11-01"] and result.partitions_written == 1
    partition = env.meta.get_silver_partitions()["2026-11-01"]
    assert (partition.version, partition.row_count, partition.schema_version) == (1, 2, 1)
    assert partition.source_archives == ["2026-11-01T22:00:00Z"]
    assert (
        partition.object_key
        == f"silver/events/event_date=2026-11-01/{partition.content_hash}.parquet"
    )
    assert env.winner_ids() == ["a", "b"]
    assert env.meta.get_archive("2026-11-01T22:00:00Z").event_dates == ["2026-11-01"]


def test_late_arriving_event_updates_previous_date(env):
    env.add(D1_H23, [ev("a", "2026-11-01T23:10:00Z")])
    env.run()
    env.add(D2_H0, [ev("late", "2026-11-01T23:59:59Z"), ev("b", "2026-11-02T00:01:00Z")])
    result = env.run()
    assert result.affected_dates == ["2026-11-01", "2026-11-02"]
    parts = env.meta.get_silver_partitions()
    assert parts["2026-11-01"].version == 2 and parts["2026-11-01"].row_count == 2
    assert env.winner_ids("2026-11-01") == ["a", "late"]
    assert env.winner_ids("2026-11-02") == ["b"]
    assert parts["2026-11-01"].source_archives == ["2026-11-01T23:00:00Z", "2026-11-02T00:00:00Z"]


def test_modified_archive_replaces_rows(env):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z"), ev("b", "2026-11-01T22:02:00Z")])
    env.add(D1_H23, [ev("c", "2026-11-01T23:01:00Z")])
    env.run()
    env.add(
        D1_H22, [ev("a", "2026-11-01T22:01:00Z", login="a-v2"), ev("z", "2026-11-01T22:03:00Z")]
    )
    result = env.run()
    assert result.partitions_written == 1
    assert env.winner_ids() == ["a", "c", "z"]
    assert env.winner_by_id()["a"]["actor_login"] == "a-v2"
    transformation = env.meta.get_transformations()["2026-11-01T22:00:00Z"]
    assert transformation.content_hash == env.meta.get_archive("2026-11-01T22:00:00Z").content_hash


def test_removed_archive_removes_rows_and_promotes_duplicate(env):
    env.add(
        D1_H22,
        [ev("x", "2026-11-01T22:01:00Z", login="from-22"), ev("only22", "2026-11-01T22:05:00Z")],
    )
    env.add(
        D1_H23, [ev("x", "2026-11-01T22:01:00Z", login="from-23"), ev("c", "2026-11-01T23:01:00Z")]
    )
    env.run()
    assert env.winner_by_id()["x"]["actor_login"] == "from-22"
    assert len(env.duplicates()) == 1

    env.remove(D1_H22)
    result = env.run()
    assert result.removed_archives == ["2026-11-01T22:00:00Z"]
    assert env.winner_ids() == ["c", "x"]
    assert env.winner_by_id()["x"]["actor_login"] == "from-23"  # promoted from duplicates
    assert env.duplicates() == []
    assert "2026-11-01T22:00:00Z" not in env.meta.get_transformations()
    assert env.run() == SilverResult()  # removal is processed exactly once


def test_schema_version_change_reprocesses(env, monkeypatch):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z")])
    env.run()
    monkeypatch.setattr(builder, "SILVER_SCHEMA_VERSION", 2)
    result = env.run()
    assert result.affected_dates == ["2026-11-01"]
    partition = env.meta.get_silver_partitions()["2026-11-01"]
    assert (partition.version, partition.schema_version) == (2, 2)
    assert env.meta.get_transformations()["2026-11-01T22:00:00Z"].silver_version == 2
    assert env.run() == SilverResult()


def test_cross_partition_duplicate_expands_affected_dates(env, make_env):
    env.add(
        D1_H23, [ev("x", "2026-11-01T23:59:00Z", login="first"), ev("a", "2026-11-01T23:10:00Z")]
    )
    env.run()
    # Same event id re-emitted with a different timestamp (next day) in a later archive.
    second = [ev("x", "2026-11-02T00:00:30Z", login="second"), ev("b", "2026-11-02T00:10:00Z")]
    env.add(D2_H1, second)
    result = env.run()
    assert result.cross_partition_expansions == 1
    assert result.affected_dates == ["2026-11-01", "2026-11-02"]
    assert env.winner_by_id()["x"]["actor_login"] == "first"
    assert env.winner_ids("2026-11-02") == ["b"]
    assert [row[0] for row in env.duplicates()] == ["x"]

    full = make_env("full")
    full.add(
        D1_H23, [ev("x", "2026-11-01T23:59:00Z", login="first"), ev("a", "2026-11-01T23:10:00Z")]
    )
    full.add(D2_H1, second)
    full.run()
    assert full.winners() == env.winners()
    assert full.duplicates() == env.duplicates()


def test_cross_partition_conflict_raises_after_max_expansions(env, monkeypatch):
    env.add(D1_H22, [ev("x", "2026-11-01T22:00:00Z")])
    env.run()
    env.add(D2_H0, [ev("x", "2026-11-02T00:00:00Z")])
    monkeypatch.setattr(builder, "MAX_CROSS_PARTITION_EXPANSIONS", 0)
    with pytest.raises(CrossPartitionConflictError):
        env.run()
    assert "2026-11-02" not in env.meta.get_silver_partitions()


def test_partition_repair_from_bronze(env):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z"), ev("b", "2026-11-01T22:02:00Z")])
    env.run()
    before = env.winners()
    partition = env.meta.get_silver_partitions()["2026-11-01"]
    env.store.delete(partition.object_key)  # lost / corrupted object

    result = env.run(repair_dates=["2026-11-01"])
    assert result.affected_dates == ["2026-11-01"]
    assert result.partitions_written == 0  # identical content: version unchanged
    assert env.store.head(partition.object_key) is not None  # re-uploaded
    assert env.winners() == before
    assert env.meta.get_silver_partitions()["2026-11-01"].version == 1


def test_repair_refuses_when_bronze_deleted(env):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z")])
    env.run()
    env.meta.mark_bronze_deleted(["2026-11-01T22:00:00Z"])
    with pytest.raises(RepairRequiresBronzeError, match="repair_requires_bronze"):
        env.run(repair_dates=["2026-11-01"])


def test_no_changes_noop(env):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z")])
    env.run()
    objects_before = sorted(info.key for info in env.store.list("silver/"))
    quality_before = env.meta.ex.query("SELECT count(*) AS n FROM data_quality_results")[0]["n"]
    env.ingest(D1_H22)  # unchanged re-ingest
    assert env.run() == SilverResult()
    assert sorted(info.key for info in env.store.list("silver/")) == objects_before
    after = env.meta.ex.query("SELECT count(*) AS n FROM data_quality_results")[0]["n"]
    assert after == quality_before


def test_dry_run_writes_nothing(env):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z")])
    result = env.run(dry_run=True)
    assert result.affected_dates == ["2026-11-01"] and result.valid == 1
    assert list(env.store.list("silver/")) == []
    assert env.meta.get_silver_partitions() == {}


def test_failpoint_after_silver_upload_no_d1_change_rerun_converges(env, make_env, monkeypatch):
    env.add(D1_H22, [ev("a", "2026-11-01T22:01:00Z"), "{bad"])
    monkeypatch.setenv("GEI_FAIL_AT", "after_silver_upload")
    with pytest.raises(InjectedFailure):
        env.run()
    assert env.meta.get_silver_partitions() == {}
    assert env.meta.get_transformations() == {}
    uploaded = sorted(info.key for info in env.store.list("silver/"))
    assert uploaded  # objects exist but are not referenced yet
    monkeypatch.delenv("GEI_FAIL_AT")

    result = env.run()
    assert result.partitions_written == 1
    assert sorted(info.key for info in env.store.list("silver/")) == uploaded  # reused
    assert env.winner_ids() == ["a"]
    assert env.meta.get_silver_partitions()["2026-11-01"].version == 1


def _sequence_archives():
    return {
        "h22_v1": [
            ev("x", "2026-11-01T22:01:00Z", login="x-22"),
            ev(
                "p", "2026-11-01T22:02:00Z", type="PullRequestEvent", **{"payload.action": "opened"}
            ),
            ev("q", "2026-11-01T22:03:00Z"),
            "{malformed",
        ],
        "h23_v1": [
            ev("x", "2026-11-01T22:01:00Z", login="x-23"),
            ev("r", "2026-11-01T23:30:00Z"),
            ev("q", "2026-11-01T22:03:00Z", login="q-23"),
        ],
        "d2h0_v1": [
            ev("late", "2026-11-01T23:59:30Z"),
            ev("s", "2026-11-02T00:05:00Z"),
            ev("r", "2026-11-01T23:30:00Z", login="r-again"),
        ],
        "h23_v2": [
            ev("x", "2026-11-01T22:01:00Z", login="x-23-v2"),
            ev("r", "2026-11-01T23:30:00Z", login="r-v2"),
            ev("t", "2026-11-01T23:40:00Z"),
        ],
        "d2h1_v1": [
            ev("u", "2026-11-02T01:00:00Z"),
            ev("s", "2026-11-02T00:05:00Z", login="s-dup"),
            ev("late2", "2026-11-01T23:59:59Z"),
        ],
    }


def test_incremental_sequence_equals_full_rebuild(make_env):
    a = _sequence_archives()
    incremental = make_env("incremental")
    incremental.add(D1_H22, a["h22_v1"])
    incremental.add(D1_H23, a["h23_v1"])
    incremental.run()
    incremental.add(D2_H0, a["d2h0_v1"])  # late event for the previous date
    incremental.run()
    incremental.add(D1_H23, a["h23_v2"])  # modified archive
    incremental.add(D2_H1, a["d2h1_v1"])  # new archive with cross-archive duplicates
    incremental.run()
    incremental.remove(D1_H22)  # removed archive held winners (x, q)
    incremental.run()

    full = make_env("full")
    full.add(D1_H23, a["h23_v2"])
    full.add(D2_H0, a["d2h0_v1"])
    full.add(D2_H1, a["d2h1_v1"])
    full.run()

    assert incremental.winners() == full.winners()
    assert incremental.duplicates() == full.duplicates()
    inc_parts = incremental.meta.get_silver_partitions()
    full_parts = full.meta.get_silver_partitions()
    assert {d: p.content_hash for d, p in inc_parts.items()} == {
        d: p.content_hash for d, p in full_parts.items()
    }
    assert {d: p.row_count for d, p in inc_parts.items()} == {
        d: p.row_count for d, p in full_parts.items()
    }
    winners = incremental.winner_by_id()
    assert winners["x"]["actor_login"] == "x-23-v2"
    assert winners["s"]["actor_login"] == "s"  # d2h0 (earlier archive) beats d2h1
    assert "q" not in winners  # only in h22 (removed) and h23_v1 (replaced by v2)
    assert "p" not in winners

import time
from datetime import timedelta

import pytest

from github_engineering_intelligence.cli import EXIT_OK, Context
from github_engineering_intelligence.metadata.migrations import apply_migrations
from github_engineering_intelligence.ops.lock import (
    LockLost,
    LockNotAcquired,
    pipeline_lock,
)

TTL = timedelta(minutes=90)


def test_acquire_free(meta):
    assert meta.acquire_lock("pipeline", "a", TTL) is True
    assert meta.acquire_lock("pipeline", "a", TTL) is True  # re-entrant for the same owner


def test_second_owner_blocked(meta):
    assert meta.acquire_lock("pipeline", "a", TTL)
    assert meta.acquire_lock("pipeline", "b", TTL) is False
    with pytest.raises(LockNotAcquired), pipeline_lock(meta, "b", TTL):
        pass


def test_expired_lease_takeover(meta, clock):
    assert meta.acquire_lock("pipeline", "a", TTL)
    clock.advance(minutes=91)
    assert meta.acquire_lock("pipeline", "b", TTL) is True
    assert meta.renew_lock("pipeline", "a", TTL) is False


def test_renew_by_owner_only(meta, clock):
    meta.acquire_lock("pipeline", "a", TTL)
    clock.advance(minutes=80)
    assert meta.renew_lock("pipeline", "b", TTL) is False
    assert meta.renew_lock("pipeline", "a", TTL) is True
    clock.advance(minutes=80)  # renewed: still held
    assert meta.acquire_lock("pipeline", "b", TTL) is False


def test_release(meta):
    with pipeline_lock(meta, "a", TTL) as handle:
        handle.renew()
        assert meta.acquire_lock("pipeline", "b", TTL) is False
    assert meta.acquire_lock("pipeline", "b", TTL) is True
    meta.release_lock("pipeline", "a")  # not the owner: no effect
    assert meta.acquire_lock("pipeline", "a", TTL) is False
    meta.release_lock("pipeline", "b")
    with pipeline_lock(meta, "a", TTL) as handle:
        meta.release_lock("pipeline", "a")
        with pytest.raises(LockLost):
            handle.renew()


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.005)


@pytest.fixture
def ctx(settings, clock):
    context = Context(settings)
    apply_migrations(context.meta.ex)
    context.meta.clock = clock
    context.heartbeat_interval = 0.01
    yield context
    context.meta.ex.close()


def _expires_at(meta):
    return meta.ex.query("SELECT expires_at FROM pipeline_lock WHERE name = 'pipeline'")[0][
        "expires_at"
    ]


def test_locked_run_heartbeat_renews_lease_during_long_body(ctx, clock):
    def body(run_id, budget):
        for _ in range(3):  # 3 x 80 min: far beyond the 90-minute TTL without renewal
            before = _expires_at(ctx.meta)
            clock.advance(minutes=80)
            _wait_for(lambda b=before: _expires_at(ctx.meta) > b)
            assert ctx.meta.acquire_lock("pipeline", "scheduled-run", TTL) is False
            ctx.check_lock()
        return EXIT_OK, {}

    assert ctx.locked_run("manual", "test", body) == EXIT_OK
    assert ctx.meta.list_runs()[0].status == "succeeded"
    assert ctx.meta.acquire_lock("pipeline", "scheduled-run", TTL) is True  # released


def test_locked_run_fails_when_lease_is_taken_over(ctx, clock):
    def body(run_id, budget):
        ctx.meta.ex.execute("UPDATE pipeline_lock SET owner = 'scheduled-run'")
        _wait_for(lambda: ctx._heartbeat.lost is not None)
        return EXIT_OK, {}

    with pytest.raises(LockLost):
        ctx.locked_run("manual", "test", body)
    run = ctx.meta.list_runs()[0]
    assert run.status == "failed" and "LockLost" in run.error
    # The other run's lock is untouched.
    assert ctx.meta.acquire_lock("pipeline", "someone", TTL) is False


def test_check_lock_stops_body_after_lease_lost(ctx):
    steps = []

    def body(run_id, budget):
        ctx.meta.ex.execute("UPDATE pipeline_lock SET owner = 'scheduled-run'")
        _wait_for(lambda: ctx._heartbeat.lost is not None)
        for step in range(3):
            ctx.check_lock()
            steps.append(step)
        return EXIT_OK, {}

    with pytest.raises(LockLost):
        ctx.locked_run("manual", "test", body)
    assert steps == []

from datetime import datetime

from helpers.bronze_factory import make_event

H0 = datetime(2026, 11, 1, 0)
H1 = datetime(2026, 11, 1, 1)
H2 = datetime(2026, 11, 1, 2)


def ev(event_id, login, hour=0, minute=10):
    return make_event(
        id=event_id, created_at=f"2026-11-01T{hour:02d}:{minute:02d}:00Z", **{"actor.login": login}
    )


def test_deterministic_winner_archive_hour_then_line(env):
    env.add(H1, [ev("x", "h1-line1", 1)])
    env.add(H0, [ev("a", "a"), ev("x", "h0-line2"), ev("x", "h0-line3")])
    env.run()
    winner = env.winner_by_id()["x"]
    assert winner["actor_login"] == "h0-line2"
    assert (winner["archive_hour"], winner["source_line"]) == (H0, 2)
    losers = sorted((r[5], r[-1]) for r in env.duplicates())
    assert losers == [("h0-line3", 3), ("h1-line1", 1)]


def test_input_order_independent(make_env):
    archives = {
        H0: [ev("x", "first"), ev("a", "a"), ev("y", "y0")],
        H1: [ev("x", "second", 1), ev("y", "y1", 1)],
        H2: [ev("y", "y2", 2), ev("b", "b", 2)],
    }
    all_at_once = make_env("together")
    for hour in (H2, H0, H1):
        all_at_once.add(hour, archives[hour])
    all_at_once.run()

    one_by_one = make_env("sequential")
    for hour in (H2, H1, H0):  # latest archive first, a run after each
        one_by_one.add(hour, archives[hour])
        one_by_one.run()

    assert all_at_once.winners() == one_by_one.winners()
    assert all_at_once.duplicates() == one_by_one.duplicates()
    assert all_at_once.winner_by_id()["x"]["actor_login"] == "first"
    assert all_at_once.winner_by_id()["y"]["actor_login"] == "y0"


def test_reconciliation_raw_equals_clean_invalid_duplicate(env):
    env.add(
        H0, [ev("a", "a"), ev("b", "b"), ev("a", "dup"), "{bad", make_event(**{"repo.id": None})]
    )
    env.add(H1, [ev("b", "b-again", 1), ev("c", "c", 1)])
    result = env.run()
    assert result.raw == 7
    assert result.quarantined == 2
    assert result.duplicates == 2
    clean = len(env.winners())
    assert clean == 3
    assert result.raw == clean + result.quarantined + result.duplicates
    transformations = env.meta.get_transformations()
    t0 = transformations["2026-11-01T00:00:00Z"]
    assert (t0.raw_count, t0.valid_count, t0.quarantined_count, t0.duplicate_count) == (5, 3, 2, 1)
    assert t0.quarantine_key and env.store.head(t0.quarantine_key) is not None
    t1 = transformations["2026-11-01T01:00:00Z"]
    assert (t1.duplicate_count, t1.quarantine_key) == (1, None)
    checks = env.meta.ex.query(
        "SELECT status, observed, expected FROM data_quality_results "
        "WHERE check_name = 'silver_reconciliation'"
    )
    assert all(row["status"] == "pass" and row["observed"] == row["expected"] for row in checks)

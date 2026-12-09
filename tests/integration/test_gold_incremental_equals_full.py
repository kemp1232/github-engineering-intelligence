"""Critical: an incremental Gold refresh equals a full rebuild over the same Silver."""

from __future__ import annotations

from datetime import datetime

import pytest
from helpers.gold_env import GoldEnv

pytestmark = pytest.mark.integration

D1_22 = datetime(2026, 11, 8, 22)
D1_23 = datetime(2026, 11, 8, 23)
D2_00 = datetime(2026, 11, 9, 0)
D2_12 = datetime(2026, 11, 9, 12)
D3_03 = datetime(2026, 11, 10, 3)
D3_04 = datetime(2026, 11, 10, 4)


def test_incremental_equals_full(tmp_path, clock):
    inc = GoldEnv(tmp_path / "incremental", clock)
    for hour in (D1_22, D1_23, D2_00):
        inc.add_fixture(hour)
    inc.run()
    first = inc.gold()
    assert first.status == "published" and first.strategy == "full_rebuild"

    # D2 modified (new archive), D3 new, and an archive of D1 removed by the operator.
    inc.add_fixture(D2_12)
    inc.add_fixture(D3_03)
    inc.add_fixture(D3_04)
    inc.remove(D1_23)
    inc.run()
    second = inc.gold()
    assert second.status == "published"
    assert second.strategy == "incremental"
    # D1 lost the rows of the removed archive, D2 gained rows, D3 is new.
    assert second.affected_dates == ["2026-11-08", "2026-11-09", "2026-11-10"]

    full = GoldEnv(tmp_path / "full", clock)
    for hour in (D1_22, D2_00, D2_12, D3_03, D3_04):
        full.add_fixture(hour)
    full.run()
    rebuilt = full.gold()
    assert rebuilt.status == "published" and rebuilt.strategy == "full_rebuild"

    a, b = inc.comparable(), full.comparable()
    assert sorted(a) == sorted(b)
    for key in sorted(a):
        assert a[key] == b[key], f"{key} differs between incremental and full rebuild"

    # A forced full rebuild of the incremental environment publishes nothing new.
    before = inc.object_keys()
    forced = inc.gold(force_full=True)
    assert forced.status == "noop"
    assert inc.object_keys() == before


def test_incremental_only_touches_affected_state_months(tmp_path, clock):
    env = GoldEnv(tmp_path / "months", clock)
    for hour in (D1_22, D2_00):
        env.add_fixture(hour)
    env.run()
    env.gold()
    state_before = env.manifest()["state"]
    env.add_fixture(D3_03)
    env.run()
    result = env.gold()
    assert result.strategy == "incremental"
    assert result.affected_dates == ["2026-11-10"]
    state_after = env.manifest()["state"]
    # All fixture dates are in 2026-11, so that month is rewritten; nothing else appears.
    assert set(state_after) == set(state_before)
    for name in state_after:
        assert set(state_after[name]) == set(state_before[name]) == {"2026-11"}

"""Failure injection points used by tests and recovery drills (``GEI_FAIL_AT=<name>``)."""

from __future__ import annotations

import os
from collections.abc import Mapping

FAILPOINTS = frozenset(
    {
        "after_bronze_upload",
        "after_silver_upload",
        "after_gold_upload",
        "before_pointer",
        "after_pointer",
    }
)
ENV_VAR = "GEI_FAIL_AT"


class InjectedFailure(RuntimeError):
    pass


def validate_env(env: Mapping[str, str] | None = None) -> str | None:
    env = os.environ if env is None else env
    value = env.get(ENV_VAR) or None
    if value is not None and value not in FAILPOINTS:
        raise ValueError(f"{ENV_VAR}={value!r} is not one of {sorted(FAILPOINTS)}")
    return value


def failpoint(name: str) -> None:
    if name not in FAILPOINTS:
        raise ValueError(f"unknown failpoint {name!r}")
    if validate_env() == name:
        raise InjectedFailure(f"injected failure at {name}")

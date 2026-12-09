"""Analytics parameters (config/analytics.yml + budgets.yml ``dashboard``) and dbt vars."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from github_engineering_intelligence.config import load_yaml

HEALTH_WEIGHTS = (
    "merge_ratio",
    "review_intensity",
    "issue_closure_ratio",
    "contributor_breadth",
    "human_share",
)
TRAINING_WEIGHTS = (
    "contributor_growth",
    "contribution_growth",
    "star_trend",
    "fork_trend",
    "pr_activity_growth",
    "activity_consistency",
    "sustained_momentum",
)
RULE_FIELDS = ("repo_name", "org_login")
CATEGORY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _int(section: Mapping[str, Any], key: str, minimum: int = 0) -> int:
    value = int(section[key])
    if value < minimum:
        raise ValueError(f"{key} must be >= {minimum}")
    return value


def _weights(section: Mapping[str, Any], names: tuple[str, ...], label: str) -> dict[str, float]:
    raw = dict(section.get("weights") or {})
    if set(raw) != set(names):
        raise ValueError(f"{label}.weights must define exactly {sorted(names)}")
    weights = {name: float(raw[name]) for name in names}
    if any(w < 0 for w in weights.values()) or not math.isclose(sum(weights.values()), 1.0):
        raise ValueError(f"{label}.weights must be non-negative and sum to 1")
    return weights


@dataclass(frozen=True)
class AnalyticsParams:
    lifecycle_lookback_days: int
    health: dict[str, Any]
    training: dict[str, Any]
    dashboard: dict[str, int]
    raw: Mapping[str, Any] = field(default_factory=dict)

    def dbt_vars(self) -> dict[str, Any]:
        return {
            "gold": {"lifecycle_lookback_days": self.lifecycle_lookback_days},
            "dashboard": dict(self.dashboard),
            "health": dict(self.health),
            "training": {k: v for k, v in self.training.items() if k != "caveat"},
        }


def load_analytics(path: Path, budgets_raw: Mapping[str, Any]) -> AnalyticsParams:
    data = load_yaml(path)
    gold = data.get("gold", {})
    h = data["repository_health"]
    t = data["training"]
    caps = {k: float(v) for k, v in (h.get("caps") or {}).items()}
    if set(caps) != {"review_intensity", "contributor_breadth"} or min(caps.values()) <= 0:
        raise ValueError(
            "repository_health.caps must define positive review_intensity and contributor_breadth"
        )
    health = {
        "window_weeks": _int(h, "window_weeks", 1),
        "min_complete_weeks": _int(h, "min_complete_weeks", 1),
        "min_events": _int(h, "min_events", 1),
        "min_prs_opened": _int(h, "min_prs_opened", 0),
        "top_n": _int(h, "top_n", 1),
        "weights": _weights(h, HEALTH_WEIGHTS, "repository_health"),
        "caps": caps,
    }
    training = {
        "window_weeks": _int(t, "window_weeks", 2),
        "min_complete_weeks": _int(t, "min_complete_weeks", 2),
        "min_qualifying_contributors": _int(t, "min_qualifying_contributors", 1),
        "min_qualifying_contribution_events": _int(t, "min_qualifying_contribution_events", 1),
        "growth_cap_pct": float(t["growth_cap_pct"]),
        "top_n": _int(t, "top_n", 1),
        "weights": _weights(t, TRAINING_WEIGHTS, "training"),
        "caveat": str(t.get("caveat", "")).strip(),
    }
    if training["growth_cap_pct"] <= 0:
        raise ValueError("training.growth_cap_pct must be > 0")
    if training["min_complete_weeks"] > training["window_weeks"]:
        raise ValueError("training.min_complete_weeks cannot exceed training.window_weeks")
    d = budgets_raw.get("dashboard", {})
    dashboard = {
        "window_days": _int(d, "window_days", 7),
        "top_contributors": _int(d, "top_contributors", 1),
        "repo_index_top_n": _int(d, "repo_index_top_n", 1),
        "repo_shards": _int(d, "repo_shards", 1),
        "max_payload_bytes": _int(d, "max_payload_bytes", 1024),
    }
    return AnalyticsParams(
        lifecycle_lookback_days=_int(gold, "lifecycle_lookback_days", 1),
        health=health,
        training=training,
        dashboard=dashboard,
        raw=data,
    )


@dataclass(frozen=True)
class TechnologyRule:
    category: str
    field: str
    pattern: str
    priority: int


def load_technology_rules(path: Path) -> tuple[str, list[TechnologyRule]]:
    data = load_yaml(path)
    version = str(data.get("version") or "")
    if not version:
        raise ValueError("technology rules need a version")
    rules = []
    for item in data.get("rules") or []:
        rule = TechnologyRule(
            category=str(item["category"]),
            field=str(item["field"]),
            pattern=str(item["pattern"]),
            priority=int(item["priority"]),
        )
        if not CATEGORY_RE.match(rule.category) or rule.category == "other":
            raise ValueError(f"invalid technology category {rule.category!r}")
        if rule.field not in RULE_FIELDS:
            raise ValueError(f"rule field must be one of {RULE_FIELDS}, got {rule.field!r}")
        re.compile(rule.pattern, re.IGNORECASE)
        rules.append(rule)
    return version, rules


def classify(repository: str, rules: list[TechnologyRule]) -> str:
    """Python reference of the dbt classification (first match by priority, category)."""
    owner = repository.split("/", 1)[0]
    for rule in sorted(rules, key=lambda r: (r.priority, r.category)):
        value = repository if rule.field == "repo_name" else owner
        if re.search(rule.pattern, value, re.IGNORECASE):
            return rule.category
    return "other"

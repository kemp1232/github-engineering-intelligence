from __future__ import annotations

import pytest
from conftest import REPO_ROOT

from github_engineering_intelligence.gold.params import (
    TechnologyRule,
    classify,
    load_technology_rules,
)


def test_repository_rules_load():
    version, rules = load_technology_rules(REPO_ROOT / "config" / "technology_rules.yml")
    assert version
    assert rules
    assert classify("pytorch/pytorch", rules) == "ai-ml"


def test_priority_first_match():
    rules = [
        TechnologyRule("databases", "repo_name", "sql", 20),
        TechnologyRule("data-engineering", "repo_name", "duckdb", 10),
    ]
    assert classify("duckdb/duckdb-sql", rules) == "data-engineering"


def test_ties_break_by_category_name():
    rules = [
        TechnologyRule("web-frontend", "repo_name", "react", 10),
        TechnologyRule("mobile", "repo_name", "react", 10),
    ]
    assert classify("facebook/react-native", rules) == "mobile"


def test_case_insensitive_and_org_field():
    rules = [TechnologyRule("cloud-native", "org_login", "^kubernetes$", 10)]
    assert classify("Kubernetes/website", rules) == "cloud-native"
    assert classify("someone/kubernetes", rules) == "other"


def test_other_fallback():
    assert classify("acme/widgets", []) == "other"


def test_invalid_rules_rejected(tmp_path):
    path = tmp_path / "rules.yml"
    path.write_text(
        "version: '1'\nrules:\n  - {category: other, field: repo_name, pattern: x, priority: 1}\n"
    )
    with pytest.raises(ValueError):
        load_technology_rules(path)
    path.write_text(
        "version: '1'\nrules:\n  - {category: ai, field: owner, pattern: x, priority: 1}\n"
    )
    with pytest.raises(ValueError):
        load_technology_rules(path)

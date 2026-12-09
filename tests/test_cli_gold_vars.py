"""`gei gold vars` prints the dbt --vars JSON used by CI's `dbt parse`."""

from __future__ import annotations

import json

from conftest import REPO_ROOT

from github_engineering_intelligence.cli import main


def test_gold_vars_prints_dbt_vars_from_config(monkeypatch, capsys):
    monkeypatch.setenv("GEI_BUDGETS_PATH", str(REPO_ROOT / "config" / "budgets.yml"))
    monkeypatch.setenv("GEI_ANALYTICS_PATH", str(REPO_ROOT / "config" / "analytics.yml"))

    assert main(["gold", "vars"]) == 0

    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"gold", "dashboard", "health", "training"}
    assert data["dashboard"]["top_contributors"] == 100
    assert "caveat" not in data["training"]

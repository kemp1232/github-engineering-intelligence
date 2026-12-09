from __future__ import annotations

import shutil

from github_engineering_intelligence.gold.fingerprint import DBT_PROJECT_DIR, model_fingerprint


def _copy(tmp_path):
    target = tmp_path / "dbt"
    shutil.copytree(
        DBT_PROJECT_DIR, target, ignore=shutil.ignore_patterns("target", "logs", "dbt_packages")
    )
    return target


def test_fingerprint_is_stable(tmp_path):
    dbt = _copy(tmp_path)
    assert model_fingerprint(dbt) == model_fingerprint(dbt)
    assert len(model_fingerprint(dbt)) == 64


def test_fingerprint_changes_with_model_sql(tmp_path):
    dbt = _copy(tmp_path)
    before = model_fingerprint(dbt)
    model = dbt / "models" / "marts" / "mart_repository_daily.sql"
    model.write_text(model.read_text() + "\n-- changed\n")
    assert model_fingerprint(dbt) != before


def test_fingerprint_changes_with_config_file(tmp_path):
    dbt = _copy(tmp_path)
    config = tmp_path / "analytics.yml"
    config.write_text("a: 1\n")
    before = model_fingerprint(dbt, {"config/analytics.yml": config})
    config.write_text("a: 2\n")
    assert model_fingerprint(dbt, {"config/analytics.yml": config}) != before


def test_fingerprint_ignores_non_definition_files(tmp_path):
    dbt = _copy(tmp_path)
    before = model_fingerprint(dbt)
    (dbt / "models" / "notes.txt").write_text("scratch")
    assert model_fingerprint(dbt) == before

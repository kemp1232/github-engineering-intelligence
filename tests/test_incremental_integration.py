
import gzip
import hashlib
import json
import os
import subprocess
import sys

from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]

TRANSFORMATIONS = (
    "github_engineering_intelligence.transformations"
)


def create_event(event_id, event_at, **overrides):
    event = {
        "id": event_id,
        "type": "PullRequestEvent",
        "created_at": event_at,
        "public": True,
        "actor": {
            "id": 101,
            "login": "developer",
        },
        "repo": {
            "id": 201,
            "name": "example/repository",
        },
        "payload": {
            "action": "opened",
        },
    }

    event.update(overrides)

    return event


def write_archive(root, name, events):
    bronze = root / "data" / "bronze"
    bronze.mkdir(parents=True, exist_ok=True)

    path = bronze / name

    with gzip.open(path, "wt", encoding="utf-8") as file:
        for event in events:
            file.write(json.dumps(event) + "\n")

    return path


def run_pipeline(root, module, extra_env=None):
    env = os.environ.copy()

    env.pop("SIMULATE_PUBLICATION_FAILURE", None)
    env.pop("SIMULATE_PUBLICATION_CRASH", None)

    env["SPARK_LOCAL_IP"] = "127.0.0.1"

    env["PYTHONPATH"] = os.pathsep.join(
        filter(
            None,
            [
                str(PROJECT_ROOT / "src"),
                env.get("PYTHONPATH"),
            ],
        )
    )

    if extra_env:
        env.update(extra_env)

    return subprocess.run(
        [
            sys.executable,
            "-m",
            f"{TRANSFORMATIONS}.{module}",
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def assert_success(result):
    assert result.returncode == 0, (
        result.stdout + "\n" + result.stderr
    )


def fingerprint_files(path):
    return {
        str(file.relative_to(path)): hashlib.sha256(
            file.read_bytes()
        ).hexdigest()
        for file in path.rglob("*.parquet")
    }


@pytest.fixture
def pipeline_root(tmp_path):
    write_archive(
        tmp_path,
        "2026-11-01-0.json.gz",
        [
            create_event(
                "1001",
                "2026-11-01T00:00:00Z",
            ),
        ],
    )

    write_archive(
        tmp_path,
        "2026-11-02-0.json.gz",
        [
            create_event(
                "1002",
                "2026-11-02T00:00:00Z",
            ),
        ],
    )

    return tmp_path


def test_incremental_pipeline(pipeline_root):
    root = pipeline_root

    silver = root / "data" / "silver" / "events"

    quarantine = (
        root / "data" / "quarantine" / "events"
    )

    unaffected = silver / "event_date=2026-11-01"

    # Phase 1: Initial full rebuild.
    result = run_pipeline(root, "silver")

    assert_success(result)

    assert unaffected.exists()

    assert (
        silver / "event_date=2026-11-02"
    ).exists()

    original_unaffected = fingerprint_files(unaffected)

    assert original_unaffected

    # Phase 2: Add new, duplicate, and invalid events.
    write_archive(
        root,
        "2026-11-02-1.json.gz",
        [
            create_event(
                "1003",
                "2026-11-02T01:00:00Z",
            ),
            create_event(
                "1002",
                "2026-11-02T00:00:00Z",
            ),
            create_event(
                None,
                "2026-11-02T01:30:00Z",
            ),
        ],
    )

    result = run_pipeline(root, "incremental")

    assert_success(result)

    assert "Total Silver records: 3" in result.stdout
    assert "Total quarantine records: 1" in result.stdout

    assert (
        fingerprint_files(unaffected)
        == original_unaffected
    )

    # Verify all three archives are checkpointed.
    result = run_pipeline(
        root,
        "transformation_manifest",
    )

    assert_success(result)
    assert "Processed archives: 3" in result.stdout
    assert "Unchanged: 3" in result.stdout

    # Phase 3: Verify idempotency.
    before = fingerprint_files(silver)

    result = run_pipeline(root, "incremental")

    assert_success(result)
    assert "No changes detected" in result.stdout

    assert fingerprint_files(silver) == before

    # Phase 4: Simulate publication failure.
    quarantine_before = fingerprint_files(quarantine)

    write_archive(
        root,
        "2026-11-02-2.json.gz",
        [
            create_event(
                "1004",
                "2026-11-02T02:00:00Z",
            ),
        ],
    )

    result = run_pipeline(
        root,
        "incremental",
        {
            "SIMULATE_PUBLICATION_FAILURE": "1",
        },
    )

    assert result.returncode == 1
    assert "Rollback completed" in result.stdout

    assert (
        "Simulated publication failure"
        in result.stderr
    )

    assert fingerprint_files(silver) == before

    assert (
        fingerprint_files(quarantine)
        == quarantine_before
    )

    result = run_pipeline(
        root,
        "transformation_manifest",
    )

    assert_success(result)
    assert "Processed archives: 3" in result.stdout
    assert "New: 1" in result.stdout

    # Phase 5: Successfully retry publication.
    result = run_pipeline(root, "incremental")

    assert_success(result)
    assert "Total Silver records: 4" in result.stdout
    assert "Total quarantine records: 1" in result.stdout

    assert (
        fingerprint_files(unaffected)
        == original_unaffected
    )

    result = run_pipeline(
        root,
        "transformation_manifest",
    )

    assert_success(result)
    assert "Processed archives: 4" in result.stdout
    assert "Unchanged: 4" in result.stdout

    assert not (
        root / "data" / "recovery" / "publication"
    ).exists()

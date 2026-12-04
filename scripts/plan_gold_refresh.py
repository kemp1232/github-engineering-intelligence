
import argparse
import hashlib
import json
import subprocess
import sys

from datetime import datetime, timezone
from pathlib import Path

from github_engineering_intelligence.loading.loading_manifest import (
    get_loaded_partitions,
)

import os
PROJECT_ROOT = Path(__file__).resolve().parents[1]

DBT_PROJECT = PROJECT_ROOT / "dbt"

CHECKPOINT_PATH = (
    PROJECT_ROOT
    / "data/metadata/gold_checkpoint.json"
)

CHECKPOINT_VERSION = 1

REFRESH_MARKER_PATH = (
    PROJECT_ROOT
    / "data/metadata/gold_refresh_in_progress.json"
)

def get_model_fingerprint():
    paths = [
        DBT_PROJECT / "dbt_project.yml",
        DBT_PROJECT / "profiles.yml",
        PROJECT_ROOT / "uv.lock",
        PROJECT_ROOT / "scripts/run_dbt.py",
    ]

    for directory in ("models", "tests", "macros"):
        paths.extend(
            path
            for path in (DBT_PROJECT / directory).rglob("*")
            if path.is_file()
            and path.suffix in (".sql", ".yml", ".yaml", ".md")
        )

    files = []

    for path in sorted(paths):
        files.append({
            "path": str(
                path.relative_to(PROJECT_ROOT)
            ),
            "sha256": hashlib.sha256(
                path.read_bytes()
            ).hexdigest(),
        })

    serialized = json.dumps(
        files,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


def get_source_snapshot():
    loaded = get_loaded_partitions()

    if not loaded:
        raise RuntimeError(
            "Silver loading manifest is empty."
        )

    return {
        event_date: {
            "content_hash": metadata["content_hash"],
            "row_count": metadata["row_count"],
            "schema_version": metadata["schema_version"],
        }
        for event_date, metadata in sorted(loaded.items())
    }


def get_current_state():
    return {
        "checkpoint_version": CHECKPOINT_VERSION,
        "model_fingerprint": get_model_fingerprint(),
        "partitions": get_source_snapshot(),
    }


def read_checkpoint():
    if not CHECKPOINT_PATH.exists():
        return None

    checkpoint = json.loads(
        CHECKPOINT_PATH.read_text()
    )

    if checkpoint.get(
        "checkpoint_version"
    ) != CHECKPOINT_VERSION:
        raise RuntimeError(
            "Unsupported Gold checkpoint version."
        )

    return checkpoint


def save_checkpoint(state):
    CHECKPOINT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    checkpoint = {
        **state,
        "completed_at": datetime.now(
            timezone.utc
        ).isoformat(),
    }

    temporary_path = CHECKPOINT_PATH.with_suffix(
        ".json.part"
    )

    temporary_path.write_text(
        json.dumps(
            checkpoint,
            indent=2,
            sort_keys=True,
        ) + "\n"
    )

    temporary_path.replace(CHECKPOINT_PATH)


def plan_refresh(current, previous):
    current_dates = set(
        current["partitions"]
    )

    if previous is None:
        return {
            "strategy": "full_rebuild",
            "reason": "No successful Gold checkpoint",
            "new": sorted(current_dates),
            "modified": [],
            "removed": [],
            "unchanged": [],
        }

    previous_dates = set(
        previous["partitions"]
    )

    new = current_dates - previous_dates
    removed = previous_dates - current_dates

    common = current_dates & previous_dates

    modified = {
        date
        for date in common
        if current["partitions"][date]
        != previous["partitions"][date]
    }

    unchanged = common - modified

    models_changed = (
        current["model_fingerprint"]
        != previous["model_fingerprint"]
    )

    if models_changed:
        strategy = "full_rebuild"
        reason = "dbt project files changed"

    elif removed:
        strategy = "full_rebuild"
        reason = "Silver partitions removed"

    elif new or modified:
        strategy = "incremental_candidate"
        reason = "Silver partitions changed"

    else:
        strategy = "no_refresh"
        reason = "No tracked changes detected"

    return {
        "strategy": strategy,
        "reason": reason,
        "new": sorted(new),
        "modified": sorted(modified),
        "removed": sorted(removed),
        "unchanged": sorted(unchanged),
    }



def mark_refresh_started(state, strategy):
    REFRESH_MARKER_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path = REFRESH_MARKER_PATH.with_suffix(
        ".json.part"
    )

    temporary_path.write_text(
        json.dumps(
            {
                "strategy": strategy,
                "started_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "target_state": state,
            },
            indent=2,
            sort_keys=True,
        ) + "\n"
    )

    temporary_path.replace(REFRESH_MARKER_PATH)


def mark_refresh_completed():
    REFRESH_MARKER_PATH.unlink(
        missing_ok=True
    )


def run_dbt(*args):
    subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts/run_dbt.py"),
            *args,
        ],
        cwd=PROJECT_ROOT,
        check=True,
    )




def bootstrap():
    before = get_current_state()

    mark_refresh_started(
        before,
        "full_rebuild",
    )

    print(
        "Executing full dbt build...",
        flush=True,
    )

    run_dbt(
        "build",
        "--full-refresh",
    )

    after = get_current_state()

    if before != after:
        raise RuntimeError(
            "Source or model definitions changed "
            "during the build. Checkpoint not saved."
        )

    save_checkpoint(after)

    mark_refresh_completed()

    print("\nGold checkpoint saved.")
    print(f"Path: {CHECKPOINT_PATH}")
    print(
        f"Partitions checkpointed: "
        f"{len(after['partitions'])}"
    )

def inject_failure(step):
    configured_step = os.getenv(
        "GEI_GOLD_FAIL_AT"
    )

    if configured_step == step:
        raise RuntimeError(
            f"Injected Gold refresh failure: {step}"
        )

def execute_refresh():
    if REFRESH_MARKER_PATH.exists():
        print(
            "Unfinished Gold refresh detected. "
            "Recovering with a full rebuild.",
            flush=True,
        )

        bootstrap()
        return

    before = get_current_state()
    previous = read_checkpoint()

    plan = plan_refresh(
        before,
        previous,
    )

    strategy = plan["strategy"]

    print(
        json.dumps(plan, indent=2),
        flush=True,
    )

    if strategy == "no_refresh":
        print("No Gold refresh required.")
        return

    if strategy == "full_rebuild":
        bootstrap()
        return

    if strategy != "incremental_candidate":
        raise RuntimeError(
            f"Unsupported refresh strategy: {strategy}"
        )

    affected_dates = sorted(
        set(plan["new"])
        | set(plan["modified"])
    )

    if not affected_dates:
        raise RuntimeError(
            "No affected dates identified."
        )

    empty_partitions = [
        event_date
        for event_date in affected_dates
        if before["partitions"][event_date]["row_count"] == 0
    ]

    if empty_partitions:
        print(
            "Empty affected partitions detected. "
            "Falling back to full rebuild.",
            flush=True,
        )

        bootstrap()
        return

    mark_refresh_started(
        before,
        "incremental",
    )

    print(
        "\nValidating Silver source...",
        flush=True,
    )

    run_dbt(
        "test",
        "--select",
        "source:silver.github_events",
    )

    print(
        "\nRefreshing daily marts...",
        flush=True,
    )

    run_dbt(
        "run",
        "--select",
        "mart_repository_daily",
        "mart_contributor_daily",
        "--vars",
        json.dumps({
            "affected_dates": affected_dates,
        }),
    )
    inject_failure("after_daily_marts")
    print(
        "\nRefreshing lifecycle marts...",
        flush=True,
    )

    run_dbt(
        "run",
        "--select",
        "mart_pr_lifecycle",
        "mart_issue_lifecycle",
    )
    inject_failure("after_lifecycle_marts")
    print(
        "\nValidating complete Gold layer...",
        flush=True,
    )

    run_dbt("test")
    inject_failure("before_checkpoint")

    after = get_current_state()

    if before != after:
        raise RuntimeError(
            "Source or model definitions changed "
            "during refresh. Checkpoint not saved."
        )

    save_checkpoint(after)

    mark_refresh_completed()

    print("\nIncremental Gold refresh completed.")
    print(
        f"Refreshed dates: "
        f"{', '.join(affected_dates)}"
    )
    print("Gold checkpoint saved.")



def main():
    parser = argparse.ArgumentParser()

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--bootstrap",
        action="store_true",
        help="Fully rebuild Gold and save checkpoint.",
    )

    mode.add_argument(
        "--execute",
        action="store_true",
        help="Plan and execute the required Gold refresh.",
    )

    args = parser.parse_args()

    if args.bootstrap:
        bootstrap()
        return

    if args.execute:
        execute_refresh()
        return

    current = get_current_state()
    previous = read_checkpoint()

    plan = plan_refresh(
        current,
        previous,
    )

    if REFRESH_MARKER_PATH.exists():
        plan["strategy"] = "full_rebuild"
        plan["reason"] = (
            "Unfinished Gold refresh detected"
        )

    print("Gold refresh plan")
    print("-----------------")

    print(
        json.dumps(
            plan,
            indent=2,
        )
    )



if __name__ == "__main__":
    main()

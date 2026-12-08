import argparse
import hashlib
import json
import os
import subprocess
import sys

from datetime import datetime, timezone
from pathlib import Path

from github_engineering_intelligence.loading.loading_manifest import (
    get_loaded_partitions,
)

from github_engineering_intelligence.coverage.fingerprint import (
    calculate_coverage_fingerprint,
    get_published_coverage_fingerprint,
)

from github_engineering_intelligence.coverage.verified import (
    calculate_verified_coverage,
)

from github_engineering_intelligence.coverage.sync import (
    synchronize_coverage,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DBT_PROJECT = PROJECT_ROOT / "dbt"

CHECKPOINT_PATH = (
    PROJECT_ROOT / "data/metadata/gold_checkpoint.json"
)

CHECKPOINT_VERSION = 2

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
            for path in (
                DBT_PROJECT / directory
            ).rglob("*")
            if path.is_file()
            and path.suffix in (
                ".sql", ".yml", ".yaml", ".md"
            )
        )

    files = [
        {
            "path": str(
                path.relative_to(PROJECT_ROOT)
            ),
            "sha256": hashlib.sha256(
                path.read_bytes()
            ).hexdigest(),
        }
        for path in sorted(paths)
    ]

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
        for event_date, metadata
        in sorted(loaded.items())
    }


def get_current_state():

    return {
        "checkpoint_version": CHECKPOINT_VERSION,
        "model_fingerprint": get_model_fingerprint(),
        "coverage_fingerprint": (
            get_published_coverage_fingerprint()
        ),
        "partitions": get_source_snapshot(),
    }


def read_checkpoint():

    if not CHECKPOINT_PATH.exists():
        return None

    checkpoint = json.loads(
        CHECKPOINT_PATH.read_text()
    )

    version = checkpoint.get(
        "checkpoint_version"
    )

    if version not in (1, CHECKPOINT_VERSION):
        raise RuntimeError(
            "Unsupported Gold checkpoint version."
        )

    if (
        version == CHECKPOINT_VERSION
        and not checkpoint.get("coverage_fingerprint")
    ):
        raise RuntimeError(
            "Gold checkpoint is missing "
            "its coverage fingerprint."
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
            "coverage_changed": True,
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
        event_date
        for event_date in common
        if current["partitions"][event_date]
        != previous["partitions"][event_date]
    }

    unchanged = common - modified

    version_changed = (
        current["checkpoint_version"]
        != previous["checkpoint_version"]
    )

    models_changed = (
        current["model_fingerprint"]
        != previous["model_fingerprint"]
    )

    coverage_changed = (
        current.get("coverage_fingerprint")
        != previous.get("coverage_fingerprint")
    )

    if version_changed:

        strategy = "full_rebuild"
        reason = "Gold checkpoint version changed"

    elif models_changed:

        strategy = "full_rebuild"
        reason = "dbt project files changed"

    elif removed:

        strategy = "full_rebuild"
        reason = "Silver partitions removed"

    elif new or modified:

        strategy = "incremental_candidate"
        reason = "Silver partitions changed"

    elif coverage_changed:

        strategy = "coverage_only"
        reason = "Archive coverage changed"

    else:

        strategy = "no_refresh"
        reason = "No tracked changes detected"

    return {
        "strategy": strategy,
        "reason": reason,
        "coverage_changed": coverage_changed,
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

    temporary_path.replace(
        REFRESH_MARKER_PATH
    )


def mark_refresh_completed():

    REFRESH_MARKER_PATH.unlink(
        missing_ok=True
    )


def run_dbt(*args):

    subprocess.run(
        [
            sys.executable,
            str(
                PROJECT_ROOT / "scripts/run_dbt.py"
            ),
            *args,
        ],
        cwd=PROJECT_ROOT,
        check=True,
    )


def inject_failure(step):

    if os.getenv("GEI_GOLD_FAIL_AT") == step:

        raise RuntimeError(
            f"Injected Gold refresh failure: {step}"
        )


def finalize_refresh(before):

    after = get_current_state()

    if before != after:

        raise RuntimeError(
            "Source or model definitions changed "
            "during refresh. Checkpoint not saved."
        )

    save_checkpoint(after)

    mark_refresh_completed()

    print("\nGold checkpoint saved.")

    print(
        f"Partitions checkpointed: "
        f"{len(after['partitions'])}"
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

    inject_failure("before_checkpoint")

    finalize_refresh(before)


def refresh_coverage_only(before):

    mark_refresh_started(
        before,
        "coverage_only",
    )

    print(
        "\nValidating archive coverage source...",
        flush=True,
    )

    run_dbt(
        "test",
        "--select",
        "source:silver.archive_coverage",
        "--exclude",
        "weekly_coverage_reconciliation",
    )

    print(
        "\nRefreshing coverage and retention marts...",
        flush=True,
    )

    run_dbt(
        "run",
        "--select",
        "mart_weekly_coverage",
        "mart_contributor_retention",
    )

    inject_failure("after_coverage_marts")

    print(
        "\nValidating complete Gold layer...",
        flush=True,
    )

    run_dbt("test")

    inject_failure("before_checkpoint")

    finalize_refresh(before)

    print("Coverage-only refresh completed.")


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

    if strategy == "coverage_only":

        refresh_coverage_only(before)
        return

    if strategy != "incremental_candidate":

        raise RuntimeError(
            f"Unsupported refresh strategy: "
            f"{strategy}"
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
        if before["partitions"][event_date]["row_count"]
        == 0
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
        "\nValidating source tables...",
        flush=True,
    )

    run_dbt(
        "test",
        "--select",
        "source:silver.github_events",
        "source:silver.archive_coverage",
        "--exclude",
        "weekly_coverage_reconciliation",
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
        "\nRefreshing weekly and retention marts...",
        flush=True,
    )

    run_dbt(
        "run",
        "--select",
        "mart_contributor_weekly",
        "mart_weekly_coverage",
        "mart_contributor_retention",
    )

    inject_failure("after_coverage_marts")

    print(
        "\nValidating complete Gold layer...",
        flush=True,
    )

    run_dbt("test")

    inject_failure("before_checkpoint")

    finalize_refresh(before)

    print(
        "\nIncremental Gold refresh completed."
    )

    print(
        f"Refreshed dates: "
        f"{', '.join(affected_dates)}"
    )


def run_synchronized_refresh(full_refresh=False):

    print(
        "Synchronizing archive coverage...",
        flush=True,
    )

    try:

        result = synchronize_coverage()

    except Exception:

        if not REFRESH_MARKER_PATH.exists():

            mark_refresh_started(
                {},
                "coverage_sync_failed",
            )

        raise

    print(
        f"Coverage status: {result['status']}"
    )

    print(
        f"Coverage published: {result['published']}"
    )

    if full_refresh:
        bootstrap()
    else:
        execute_refresh()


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
        help="Synchronize coverage and refresh Gold.",
    )

    args = parser.parse_args()

    if args.bootstrap:

        run_synchronized_refresh(
            full_refresh=True
        )

        return

    if args.execute:

        run_synchronized_refresh()

        return

    current = get_current_state()

    calculated_coverage = (
        calculate_coverage_fingerprint(
            calculate_verified_coverage()
        )
    )

    coverage_sync_required = (
        current["coverage_fingerprint"]
        != calculated_coverage
    )

    current["coverage_fingerprint"] = (
        calculated_coverage
    )

    previous = read_checkpoint()

    plan = plan_refresh(
        current,
        previous,
    )

    plan["coverage_sync_required"] = (
        coverage_sync_required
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
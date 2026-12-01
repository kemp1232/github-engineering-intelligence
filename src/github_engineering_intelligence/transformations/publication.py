
import json
import shutil
from pathlib import Path
import os
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from github_engineering_intelligence.transformations import (
    transformation_manifest as manifest,
)

from github_engineering_intelligence.transformations.incremental_writer import (
    SILVER_PATH,
    STAGING_PATH,
    QUARANTINE_PATH,
    QUARANTINE_STAGING_PATH,
)


BACKUP_PATH = Path("data/recovery/publication")
JOURNAL_PATH = BACKUP_PATH / "journal.json"


def remove_directory(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)


def finish_recovery() -> None:
    # Move the backup out of the active recovery location
    # before deleting it.
    completed = BACKUP_PATH.with_name("completed")

    remove_directory(completed)
    BACKUP_PATH.rename(completed)
    remove_directory(completed)


def recover_pending_publication() -> None:
    if not JOURNAL_PATH.exists():
        # No publication could have started yet.
        remove_directory(BACKUP_PATH)
        return

    journal = json.loads(JOURNAL_PATH.read_text())

    processed = manifest.get_processed_archives()

    committed = (
        processed.keys() == journal["archives"].keys()
        and all(
            processed[name]["content_hash"]
            == metadata["content_hash"]
            and processed[name]["schema_version"]
            == journal["schema_version"]
            for name, metadata in journal["archives"].items()
        )
    )

    if committed:
        print("Previously committed publication recovered.")

    else:
        print("Recovering unfinished publication...")

        for item in journal["partitions"]:
            destination = SILVER_PATH / item["name"]
            backup = BACKUP_PATH / "silver" / item["name"]

            remove_directory(destination)

            if item["existed"]:
                shutil.copytree(backup, destination)

        remove_directory(QUARANTINE_PATH)

        shutil.copytree(
            BACKUP_PATH / "quarantine",
            QUARANTINE_PATH,
        )

        print("Rollback completed.")

    finish_recovery()


def publish_partitions(
    spark: SparkSession,
    affected_dates: list[str],
    current_archives: dict,
    archive_event_dates: dict,
) -> None:

    if BACKUP_PATH.exists():
        raise RuntimeError(
            "Pending publication recovery required"
        )

    if manifest.scan_archives() != current_archives:
        raise RuntimeError(
            "Bronze archives changed before publication"
        )

    staged_df = spark.read.parquet(str(STAGING_PATH))

    expected_partitions = {
        f"event_date={date}"
        for date in affected_dates
    }

    staged_partitions = {
        path.name
        for path in STAGING_PATH.iterdir()
        if path.is_dir()
        and path.name.startswith("event_date=")
    }

    if staged_partitions != expected_partitions:
        raise RuntimeError(
            "Staged partitions do not match execution plan"
        )

    existing_df = spark.read.parquet(str(SILVER_PATH))

    unaffected_count = existing_df.filter(
        ~F.col("event_date").cast("string").isin(
            affected_dates
        )
    ).count()

    expected_silver_count = (
        unaffected_count + staged_df.count()
    )

    expected_quarantine_count = spark.read.parquet(
        str(QUARANTINE_STAGING_PATH)
    ).count()

    # Prepare backups before modifying published datasets.
    BACKUP_PATH.mkdir(parents=True)
    (BACKUP_PATH / "silver").mkdir()

    partitions = []

    for name in sorted(expected_partitions):
        source = SILVER_PATH / name

        partitions.append({
            "name": name,
            "existed": source.exists(),
        })

        if source.exists():
            shutil.copytree(
                source,
                BACKUP_PATH / "silver" / name,
            )

    shutil.copytree(
        QUARANTINE_PATH,
        BACKUP_PATH / "quarantine",
    )

    journal = {
        "partitions": partitions,
        "archives": current_archives,
        "schema_version": manifest.SCHEMA_VERSION,
    }

    temporary_journal = BACKUP_PATH / "journal.tmp"

    temporary_journal.write_text(
        json.dumps(journal, indent=2)
    )

    temporary_journal.replace(JOURNAL_PATH)

    try:
        for name in sorted(expected_partitions):
            destination = SILVER_PATH / name
            staged = STAGING_PATH / name

            remove_directory(destination)
            staged.rename(destination)

        # NEW: Failure injection
        if os.getenv("SIMULATE_PUBLICATION_FAILURE") == "1":
            raise RuntimeError(
                "Simulated publication failure"
            )

        # Simulate abrupt process termination.
        if os.getenv("SIMULATE_PUBLICATION_CRASH") == "1":
            print(
                "Simulating abrupt process termination...",
                flush=True,
            )

            os._exit(99)

        print("Publishing quarantine dataset...")

        remove_directory(QUARANTINE_PATH)

        QUARANTINE_STAGING_PATH.rename(
            QUARANTINE_PATH
        )

        published_df = spark.read.parquet(
            str(SILVER_PATH)
        )

        published_count = published_df.count()

        if published_count != expected_silver_count:
            raise RuntimeError(
                "Published Silver count mismatch"
            )

        if (
            published_df.select("event_id")
            .distinct().count()
            != published_count
        ):
            raise RuntimeError(
                "Published dataset contains duplicates"
            )

        quarantine_count = spark.read.parquet(
            str(QUARANTINE_PATH)
        ).count()

        if quarantine_count != expected_quarantine_count:
            raise RuntimeError(
                "Published quarantine count mismatch"
            )

        if manifest.scan_archives() != current_archives:
            raise RuntimeError(
                "Bronze archives changed during publication"
            )

        print("Published Silver verification: PASSED")
        print("Published quarantine verification: PASSED")
        print(f"Total Silver records: {published_count}")
        print(f"Total quarantine records: {quarantine_count}")

        manifest.save_checkpoint(
            current_archives,
            archive_event_dates,
        )

    except BaseException:
        recover_pending_publication()
        raise

    finish_recovery()

    print("\nPublication completed successfully.")
    print("Transformation checkpoint updated.")
    print("Recovery backup removed.")


from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from github_engineering_intelligence.transformations import (
    transformation_manifest as manifest,
)
from github_engineering_intelligence.transformations.schemas import (
    GITHUB_EVENT_SCHEMA,
)
from github_engineering_intelligence.transformations.spark_session import (
    create_spark_session,
)
from github_engineering_intelligence.transformations.flatten import (
    flatten_events,
)
from github_engineering_intelligence.transformations.partition_planner import (
    plan_partitions,
)
from github_engineering_intelligence.transformations.incremental_writer import (
    prepare_partitions,
    stage_partitions,
)

from github_engineering_intelligence.transformations.incremental_writer import (
    prepare_partitions,
    stage_partitions,
    verify_cross_partition_duplicates,
    stage_quarantine,
)

from github_engineering_intelligence.transformations.publication import (
    publish_partitions,
    recover_pending_publication,
)

def discover_event_dates(
    spark: SparkSession,
    archive_names: list[str],
) -> dict:

    archive_event_dates = {
        name: []
        for name in archive_names
    }

    if not archive_names:
        return archive_event_dates

    paths = [
        str(manifest.BRONZE_DIR / name)
        for name in archive_names
    ]

    raw_df = (
        spark.read
        .schema(GITHUB_EVENT_SCHEMA)
        .option("mode", "PERMISSIVE")
        .json(paths)
    )

    flat_df = flatten_events(raw_df)

    rows = (
        flat_df
        .withColumn(
            "archive_name",
            F.regexp_extract(
                "source_file",
                r"([^/]+)$",
                1,
            ),
        )
        .groupBy("archive_name")
        .agg(
            F.collect_set(
                F.col("event_date").cast("string")
            ).alias("event_dates")
        )
        .collect()
    )

    for row in rows:
        archive_event_dates[row.archive_name] = (
            sorted(row.event_dates)
        )

    return archive_event_dates


def main():
    manifest.initialize_manifest()

    recover_pending_publication()
    current = manifest.scan_archives()
    processed = manifest.get_processed_archives()

    changes = manifest.detect_changes(
        current,
        processed,
    )

    print("\nArchive change detection")
    print("------------------------")

    for status, names in changes.items():
        print(f"{status.capitalize()}: {len(names)}")

    changed_archives = (
        changes["new"] + changes["modified"]
    )

    if not changed_archives and not changes["removed"]:
        print("\nNo changes detected.")
        return

    current_event_dates = {}

    if changed_archives:
        spark = create_spark_session()
        spark.sparkContext.setLogLevel("ERROR")

        try:
            current_event_dates = discover_event_dates(
                spark,
                changed_archives,
            )
        finally:
            spark.stop()

    plan = plan_partitions(
        changes,
        processed,
        current_event_dates,
    )

    print("\nIncremental transformation plan")
    print("--------------------------------")

    print("\nAffected dates:")

    for date in plan["affected_dates"]:
        print(f"  {date}")

    print("\nArchives to process:")

    for name in plan["archives_to_process"]:
        print(f"  {name}")

    print(f"\nTotal available archives: {len(current)}")
    print(
        "Archives to process: "
        f"{len(plan['archives_to_process'])}"
    )
    print(
        "Archives to skip: "
        f"{len(current) - len(plan['archives_to_process'])}"
    )

    
    if changes["modified"] or changes["removed"]:
        print(
            "\nModified or removed archives detected."
            " Full rebuild required."
        )
        return

    
    # Ensure every new archive is included in the rebuild.
    if any(
        name not in plan["archives_to_process"]
        for name in changes["new"]
    ):
        raise RuntimeError(
            "New archive has no rebuildable event dates."
            " Full rebuild required."
        )

    if not plan["affected_dates"]:
        print("\nNo dated partitions to rebuild.")
        return


    spark = create_spark_session()
    spark.sparkContext.setLogLevel("ERROR")

    try:
        clean_df = prepare_partitions(
            spark,
            plan["archives_to_process"],
            plan["affected_dates"],
        )

        stage_partitions(
            spark,
            clean_df,
        )

        verify_cross_partition_duplicates(
            spark,
            plan["affected_dates"],
        )

        stage_quarantine(
            spark,
            plan["archives_to_process"],
        )

        if manifest.scan_archives() != current:
            raise RuntimeError(
                "Bronze archives changed during processing"
            )

        print("Source fingerprint verification: PASSED")

        
        archive_event_dates = {
            name: metadata["event_dates"]
            for name, metadata in processed.items()
        }

        archive_event_dates.update(
            current_event_dates
        )

        publish_partitions(
            spark,
            plan["affected_dates"],
            current,
            archive_event_dates,
        )


    finally:
        spark.stop()



if __name__ == "__main__":
    main()

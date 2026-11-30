
from pathlib import Path

from pyspark.sql import SparkSession, DataFrame
from pyspark.sql import functions as F

from github_engineering_intelligence.transformations import (
    transformation_manifest as manifest,
)
from github_engineering_intelligence.transformations.schemas import (
    GITHUB_EVENT_SCHEMA,
)
from github_engineering_intelligence.transformations.flatten import (
    flatten_events,
)
from github_engineering_intelligence.transformations.quality import (
    validate_events,
    deduplicate_events,
)


STAGING_PATH = Path("data/staging/silver/events")

SILVER_PATH = Path("data/silver/events")

QUARANTINE_PATH = Path("data/quarantine/events")

QUARANTINE_STAGING_PATH = Path(
    "data/staging/quarantine/events"
)


def verify_cross_partition_duplicates(
    spark: SparkSession,
    affected_dates: list[str],
) -> None:

    existing_df = spark.read.parquet(
        str(SILVER_PATH)
    )

    staged_df = spark.read.parquet(
        str(STAGING_PATH)
    )

    unaffected_ids = existing_df.filter(
        ~F.col("event_date").cast("string").isin(
            affected_dates
        )
    ).select("event_id")

    staged_ids = staged_df.select("event_id")

    conflicts = staged_ids.join(
        unaffected_ids,
        on="event_id",
        how="inner",
    )

    conflict_count = conflicts.count()

    if conflict_count > 0:
        raise RuntimeError(
            f"Found {conflict_count} cross-partition "
            "duplicate matches. Full rebuild required."
        )

    print(
        "Cross-partition duplicate verification: PASSED"
    )



def stage_quarantine(
    spark: SparkSession,
    archive_names: list[str],
) -> int:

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

    _, invalid_df = validate_events(flat_df)

    existing_quarantine = spark.read.parquet(
        str(QUARANTINE_PATH)
    )

    preserved_quarantine = (
        existing_quarantine.filter(
            ~F.regexp_extract(
                "source_file",
                r"([^/]+)$",
                1,
            ).isin(archive_names)
        )
    )

    updated_quarantine = (
        preserved_quarantine
        .unionByName(invalid_df)
        .cache()
    )

    try:
        expected_count = updated_quarantine.count()

        (
            updated_quarantine.write
            .mode("overwrite")
            .option("compression", "snappy")
            .parquet(str(QUARANTINE_STAGING_PATH))
        )

        actual_count = spark.read.parquet(
            str(QUARANTINE_STAGING_PATH)
        ).count()

        if expected_count != actual_count:
            raise RuntimeError(
                "Quarantine staging count mismatch"
            )

        print("Quarantine staging verification: PASSED")
        print(f"Staged quarantine records: {actual_count}")

        return actual_count

    finally:
        updated_quarantine.unpersist()



def prepare_partitions(
    spark: SparkSession,
    archive_names: list[str],
    affected_dates: list[str],
) -> DataFrame:

    if not archive_names or not affected_dates:
        raise ValueError("No partitions to prepare")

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

    valid_df, _ = validate_events(flat_df)

    affected_df = valid_df.filter(
        F.col("event_date").cast("string").isin(
            affected_dates
        )
    )

    return deduplicate_events(affected_df)


def stage_partitions(
    spark: SparkSession,
    clean_df: DataFrame,
) -> int:

    clean_df = clean_df.cache()

    try:
        expected_count = clean_df.count()

        (
            clean_df.write
            .mode("overwrite")
            .option("compression", "snappy")
            .partitionBy("event_date")
            .parquet(str(STAGING_PATH))
        )

        staged_df = spark.read.parquet(
            str(STAGING_PATH)
        )

        actual_count = staged_df.count()

        if expected_count != actual_count:
            raise RuntimeError(
                "Staging record count mismatch"
            )

        print("\nStaging verification: PASSED")
        print(f"Staged records: {actual_count}")

        return actual_count

    finally:
        clean_df.unpersist()

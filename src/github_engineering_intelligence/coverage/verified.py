import json

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from github_engineering_intelligence.coverage.weekly import (
    METADATA_PATH,
    calculate_weekly_coverage,
    get_week_start,
    parse_archive_hour,
    read_records,
)

from github_engineering_intelligence.loading.partition_scanner import (
    scan_partitions,
)


def get_verified_loaded_dates(
    metadata_path: Path,
    silver_partitions: dict,
) -> set[str]:

    loading_records = read_records(
        metadata_path / "loading.db",
        """
        SELECT
            event_date,
            content_hash,
            file_count,
            file_size_bytes
        FROM loading_manifest
        """,
    )

    verified_dates = set()

    for record in loading_records:

        event_date = record["event_date"]

        current = silver_partitions.get(event_date)

        if current is None:
            continue

        if all(
            current[field] == record[field]
            for field in (
                "content_hash",
                "file_count",
                "file_size_bytes",
            )
        ):
            verified_dates.add(event_date)

    return verified_dates


def calculate_verified_coverage(
    metadata_path: Path = METADATA_PATH,
    silver_partitions: dict | None = None,
    gold_checkpoint_current: bool = False,
) -> list[dict]:

    results = calculate_weekly_coverage(metadata_path)

    if silver_partitions is None:
        silver_partitions = scan_partitions()

    verified_loaded_dates = get_verified_loaded_dates(
        metadata_path,
        silver_partitions,
    )

    ingestion_records = read_records(
        metadata_path / "ingestion.db",
        """
        SELECT archive_hour, status
        FROM ingestion_manifest
        """,
    )

    successful_hours = {
        datetime.fromisoformat(
            record["archive_hour"].replace("Z", "+00:00")
        )
        for record in ingestion_records
        if record["status"] == "success"
    }

    transformation_records = read_records(
        metadata_path / "transformation.db",
        """
        SELECT archive_name, event_dates
        FROM transformation_manifest
        """,
    )

    verified_hours = set()

    for record in transformation_records:

        archive_hour = parse_archive_hour(
            record["archive_name"]
        )

        event_dates = json.loads(
            record["event_dates"]
        )

        if (
            archive_hour in successful_hours
            and event_dates
            and all(
                event_date in verified_loaded_dates
                for event_date in event_dates
            )
        ):
            verified_hours.add(archive_hour)

    weekly_verified = defaultdict(int)

    for hour in verified_hours:
        week = get_week_start(hour.date()).isoformat()
        weekly_verified[week] += 1

    for result in results:

        verified_loaded_hours = weekly_verified[
            result["week_start"]
        ]

        verified_gold_hours = (
            verified_loaded_hours
            if gold_checkpoint_current
            else 0
        )

        expected_hours = result["expected_hours"]

        result.update({
            "verified_loaded_hours": verified_loaded_hours,

            "verified_loaded_pct": round(
                verified_loaded_hours
                * 100 / expected_hours,
                2,
            ),

            "verified_gold_hours": verified_gold_hours,

            "verified_gold_pct": round(
                verified_gold_hours
                * 100 / expected_hours,
                2,
            ),

            "gold_checkpoint_current": (
                gold_checkpoint_current
            ),

            "has_complete_checkpoint_coverage": (
                verified_gold_hours == expected_hours
            ),
        })

    return results
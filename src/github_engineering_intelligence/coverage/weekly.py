import json
import sqlite3

from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path


METADATA_PATH = Path("data/metadata")
EXPECTED_WEEKLY_HOURS = 168


def read_records(
    database: Path,
    query: str,
) -> list[dict]:
    with sqlite3.connect(
        f"{database.resolve().as_uri()}?mode=ro",
        uri=True,
    ) as connection:
        connection.row_factory = sqlite3.Row

        return [
            dict(row)
            for row in connection.execute(query)
        ]


def get_week_start(value: date) -> date:
    return value - timedelta(days=value.weekday())


def parse_archive_hour(archive_name: str) -> datetime:
    filename = archive_name.removesuffix(".json.gz")

    archive_date, hour = filename.rsplit("-", 1)

    return datetime.fromisoformat(
        f"{archive_date}T{int(hour):02d}:00:00+00:00"
    )


def calculate_weekly_coverage(
    metadata_path: Path = METADATA_PATH,
) -> list[dict]:

    ingestion_records = read_records(
        metadata_path / "ingestion.db",
        """
        SELECT
            archive_hour,
            status
        FROM ingestion_manifest
        """,
    )

    transformation_records = read_records(
        metadata_path / "transformation.db",
        """
        SELECT
            archive_name,
            event_dates
        FROM transformation_manifest
        """,
    )

    loading_records = read_records(
        metadata_path / "loading.db",
        """
        SELECT
            event_date,
            content_hash,
            row_count,
            schema_version
        FROM loading_manifest
        """,
    )

    loading_dates = {
        record["event_date"]
        for record in loading_records
    }

    successful_hours = {
        datetime.fromisoformat(
            record["archive_hour"].replace("Z", "+00:00")
        )
        for record in ingestion_records
        if record["status"] == "success"
    }

    transformed_hours = set()
    loaded_candidate_hours = set()

    for record in transformation_records:
        archive_hour = parse_archive_hour(
            record["archive_name"]
        )

        transformed_hours.add(archive_hour)

        event_dates = json.loads(
            record["event_dates"]
        )

        if (
            archive_hour in successful_hours
            and event_dates
            and all(
                event_date in loading_dates
                for event_date in event_dates
            )
        ):
            loaded_candidate_hours.add(archive_hour)

    weekly = defaultdict(
        lambda: {
            "ingested_hours": 0,
            "transformed_hours": 0,
            "loaded_candidate_hours": 0,
        }
    )

    for hour in successful_hours:
        week = get_week_start(hour.date())
        weekly[week]["ingested_hours"] += 1

    for hour in transformed_hours:
        week = get_week_start(hour.date())
        weekly[week]["transformed_hours"] += 1

    for hour in loaded_candidate_hours:
        week = get_week_start(hour.date())
        weekly[week]["loaded_candidate_hours"] += 1

    if not weekly:
        return []

    results = []

    current_week = min(weekly)
    latest_week = max(weekly)

    while current_week <= latest_week:
        metrics = weekly[current_week]

        candidate_hours = metrics["loaded_candidate_hours"]

        coverage_pct = round(
            candidate_hours * 100 / EXPECTED_WEEKLY_HOURS,
            2,
        )

        if candidate_hours == 0:
            coverage_status = "missing"
        elif candidate_hours == EXPECTED_WEEKLY_HOURS:
            coverage_status = "complete"
        else:
            coverage_status = "partial"

        results.append({
            "week_start": current_week.isoformat(),
            "expected_hours": EXPECTED_WEEKLY_HOURS,
            **metrics,
            "coverage_pct": coverage_pct,
            "coverage_status": coverage_status,
        })

        current_week += timedelta(weeks=1)

    return results


if __name__ == "__main__":
    results = calculate_weekly_coverage()

    print(
        json.dumps(
            results,
            indent=2,
        )
    )
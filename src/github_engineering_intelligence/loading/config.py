
import os
import re

from pathlib import Path
from dotenv import load_dotenv


load_dotenv(override=False)


def validate_identifier(value: str) -> str:
    if not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*",
        value,
    ):
        raise ValueError(
            f"Invalid SQL identifier: {value}"
        )

    return value


def validate_server_path(value: str) -> str:
    segments = value.split("/")

    for segment in segments:
        validate_identifier(segment)

    return value


DATABASE = validate_identifier(
    os.getenv(
        "CLICKHOUSE_DB",
        "github_analytics",
    )
)

TARGET_TABLE = f"{DATABASE}.github_events"

STAGING_TABLE = f"{DATABASE}.github_events_staging"

SILVER_PATH = Path(
    os.getenv(
        "GEI_SILVER_PATH",
        "data/silver/events",
    )
)

SILVER_SERVER_PATH = validate_server_path(
    os.getenv(
        "GEI_SILVER_SERVER_PATH",
        "silver/events",
    )
)

MANIFEST_PATH = Path(
    os.getenv(
        "GEI_LOADING_MANIFEST_PATH",
        "data/metadata/loading.db",
    )
)

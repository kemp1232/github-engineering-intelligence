
import hashlib
import json

from datetime import date
from pathlib import Path


from github_engineering_intelligence.loading.config import (
    SILVER_PATH,
)

PARTITION_PREFIX = "event_date="


def calculate_file_hash(path: Path) -> str:
    hasher = hashlib.sha256()

    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            hasher.update(chunk)

    return hasher.hexdigest()


def fingerprint_partition(
    partition_path: Path,
) -> dict:
    files = sorted(
        partition_path.glob("*.parquet")
    )

    if not files:
        raise RuntimeError(
            f"No Parquet files found in "
            f"{partition_path}"
        )

    file_metadata = []
    total_size = 0

    for path in files:
        file_size = path.stat().st_size

        file_metadata.append({
            "name": path.name,
            "size": file_size,
            "content_hash": calculate_file_hash(path),
        })

        total_size += file_size

    serialized = json.dumps(
        file_metadata,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    content_hash = hashlib.sha256(
        serialized
    ).hexdigest()

    return {
        "content_hash": content_hash,
        "file_count": len(files),
        "file_size_bytes": total_size,
    }


def scan_partitions() -> dict:
    if not SILVER_PATH.is_dir():
        raise RuntimeError(
            f"Silver dataset not found: {SILVER_PATH}"
        )

    if not (SILVER_PATH / "_SUCCESS").is_file():
        raise RuntimeError(
            "Silver dataset has no success marker"
        )

    partitions = {}

    for path in sorted(SILVER_PATH.iterdir()):
        if not path.is_dir():
            continue

        if not path.name.startswith(
            PARTITION_PREFIX
        ):
            continue

        event_date = path.name.removeprefix(
            PARTITION_PREFIX
        )

        try:
            parsed_date = date.fromisoformat(
                event_date
            )

            if parsed_date.isoformat() != event_date:
                raise ValueError("Noncanonical date")

        except ValueError as exc:
            raise RuntimeError(
                f"Invalid partition date: {path.name}"
            ) from exc

        partitions[event_date] = (
            fingerprint_partition(path)
        )

    if not partitions:
        raise RuntimeError(
            "No Silver partitions found"
        )

    return partitions


def main():
    partitions = scan_partitions()

    print("\nSilver partition fingerprints")
    print("-----------------------------")

    print(
        f"Total partitions: {len(partitions)}"
    )

    total_files = 0
    total_size = 0

    for event_date, metadata in partitions.items():
        print(f"\nPartition: {event_date}")

        print(
            f"  Content hash: "
            f"{metadata['content_hash']}"
        )

        print(
            f"  Files: "
            f"{metadata['file_count']}"
        )

        print(
            f"  Size: "
            f"{metadata['file_size_bytes']:,} bytes"
        )

        total_files += metadata["file_count"]

        total_size += metadata["file_size_bytes"]

    print("\nSummary")
    print("-------")

    print(f"Total Parquet files: {total_files}")

    print(
        f"Total size: "
        f"{total_size / (1024 ** 2):.2f} MiB"
    )


if __name__ == "__main__":
    main()

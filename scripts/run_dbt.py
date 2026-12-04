
import os
import subprocess
import sys

from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DBT_PROJECT = PROJECT_ROOT / "dbt"


def main():
    load_dotenv(
        PROJECT_ROOT / ".env",
        override=False,
    )

    required_variables = [
        "DBT_CLICKHOUSE_USER",
        "DBT_CLICKHOUSE_PASSWORD",
    ]

    for name in required_variables:
        if not os.getenv(name):
            raise RuntimeError(
                f"Missing environment variable: {name}"
            )

    environment = os.environ.copy()

    environment[
        "DBT_ENV_SECRET_CLICKHOUSE_PASSWORD"
    ] = environment["DBT_CLICKHOUSE_PASSWORD"]

    dbt_executable = Path(
        sys.executable
    ).parent / "dbt"

    command = [
        str(dbt_executable),
        *sys.argv[1:],
        "--project-dir",
        str(DBT_PROJECT),
        "--profiles-dir",
        str(DBT_PROJECT),
    ]

    result = subprocess.run(
        command,
        cwd=DBT_PROJECT,
        env=environment,
        check=False,
    )

    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

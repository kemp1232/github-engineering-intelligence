
import os

import clickhouse_connect

from clickhouse_connect.driver.client import Client
from dotenv import load_dotenv

from github_engineering_intelligence.loading.config import (
    DATABASE,
)

def create_client() -> Client:
    load_dotenv()

    username = os.getenv("CLICKHOUSE_USER")
    password = os.getenv("CLICKHOUSE_PASSWORD")

    if not username or not password:
        raise RuntimeError(
            "ClickHouse credentials are not configured"
        )

    return clickhouse_connect.get_client(
        host=os.getenv(
            "CLICKHOUSE_HOST", "127.0.0.1"
        ),
        port=int(
            os.getenv("CLICKHOUSE_PORT", "8123")
        ),
        username=username,
        password=password,
        database=DATABASE,
        connect_timeout=10,
        send_receive_timeout=120,
        query_retries=2,
        client_name="github-engineering-intelligence",
        settings={
            "insert_null_as_default": 0,
        },
    )


def main():
    client = create_client()

    try:
        print("\nClickHouse connection")
        print("---------------------")

        version = client.command(
            "SELECT version()"
        )

        database = client.command(
            "SELECT currentDatabase()"
        )

        print(f"Server version: {version}")
        print(f"Database: {database}")

        print("\nDataset verification")
        print("--------------------")

        result = client.query("""
            SELECT
                count() AS total_events,
                uniqExact(event_id) AS unique_events
            FROM github_events
        """)

        total, unique = result.first_row

        print(f"Total events: {total:,}")
        print(f"Unique events: {unique:,}")
        print(f"Duplicates: {total - unique:,}")

        staging_count = client.command("""
            SELECT count()
            FROM github_events_staging
        """)

        print(f"Staging records: {staging_count}")

        print("\nPartition distribution")
        print("----------------------")

        result = client.query("""
            SELECT
                event_date,
                count() AS total_events
            FROM github_events
            GROUP BY event_date
            ORDER BY event_date
        """)

        for event_date, count in result.result_rows:
            print(f"{event_date}: {count:,}")

        print("\nConnection verification: PASSED")

    finally:
        client.close()


if __name__ == "__main__":
    main()

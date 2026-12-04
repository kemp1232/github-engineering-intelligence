
import clickhouse_connect

from dotenv import dotenv_values


def main():
    config = dotenv_values(".env")

    client = clickhouse_connect.get_client(
        host=config.get(
            "CLICKHOUSE_HOST",
            "127.0.0.1",
        ),
        port=int(
            config.get("CLICKHOUSE_PORT", "8123")
        ),
        username=config["DBT_CLICKHOUSE_USER"],
        password=config["DBT_CLICKHOUSE_PASSWORD"],
        database="github_analytics_gold",
    )

    try:
        print("dbt access verification")
        print("-----------------------")

        identity = client.query(
            "SELECT currentUser(), currentDatabase()"
        ).result_rows[0]

        print(f"User: {identity[0]}")
        print(f"Database: {identity[1]}")

        assert identity[0] == "gei_dbt"
        assert identity[1] == "github_analytics_gold"

        source_count = client.query("""
            SELECT count()
            FROM github_analytics.github_events
        """).result_rows[0][0]

        print(f"Silver events: {source_count:,}")

        assert source_count == 96056

        print("\nGranted permissions:")

        for row in client.query(
            "SHOW GRANTS"
        ).result_rows:
            print(row[0])

        print("\nChecking Gold model management...")

        client.command("""
            CREATE TABLE github_analytics_gold.__dbt_access_test
            (
                id UInt64
            )
            ENGINE = MergeTree
            ORDER BY id
        """)

        try:
            client.command("""
                INSERT INTO
                    github_analytics_gold.__dbt_access_test
                VALUES (1), (2), (3)
            """)

            count = client.query("""
                SELECT count()
                FROM github_analytics_gold.__dbt_access_test
            """).result_rows[0][0]

            assert count == 3

            print("Create table: PASSED")
            print("Insert records: PASSED")
            print("Read records: PASSED")

            client.command("""
                TRUNCATE TABLE
                    github_analytics_gold.__dbt_access_test
            """)

            count = client.query("""
                SELECT count()
                FROM github_analytics_gold.__dbt_access_test
            """).result_rows[0][0]

            assert count == 0

            print("Truncate table: PASSED")

        finally:
            client.command("""
                DROP TABLE IF EXISTS
                    github_analytics_gold.__dbt_access_test
            """)

        print("Drop table: PASSED")

        print("\nChecking Silver write permissions...")

        checks = [
            "INSERT ON github_analytics.github_events",
            "ALTER TABLE ON github_analytics.github_events",
            "DROP TABLE ON github_analytics.github_events",
            "TRUNCATE ON github_analytics.github_events",
        ]

        for permission in checks:
            allowed = client.query(
                f"CHECK GRANT {permission}"
            ).result_rows[0][0]

            assert allowed == 0, (
                f"Unexpected privilege: {permission}"
            )

            print(f"{permission}: DENIED (expected)")

        print("\ndbt access verification: PASSED")

    finally:
        client.close()


if __name__ == "__main__":
    main()

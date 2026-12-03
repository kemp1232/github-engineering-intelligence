
import os
import sqlite3
import subprocess
import sys

from pathlib import Path

import clickhouse_connect
import pytest

from dotenv import dotenv_values

import shutil

from datetime import datetime, timezone

import pyarrow as pa
import pyarrow.parquet as pq


PROJECT_ROOT = Path(__file__).resolve().parents[2]

TEST_DATABASE = "github_analytics_test"
TEST_USERNAME = "gei_test"

TEST_TARGET = f"{TEST_DATABASE}.github_events"
TEST_STAGING = f"{TEST_DATABASE}.github_events_staging"

TEST_SILVER_PATH = (
    PROJECT_ROOT / "data/test/silver/events"
)

TEST_SERVER_PATH = "silver_test/events"


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_CLICKHOUSE_INTEGRATION") != "1",
        reason="ClickHouse integration tests require explicit opt-in",
    ),
]

def get_target_snapshot(client):
    result = client.query(f"""
        SELECT
            event_date,
            count(),
            uniqExact(event_id),
            sumWithOverflow(
                cityHash64(
                    toJSONString(tuple(*))
                )
            )
        FROM {TEST_TARGET}
        GROUP BY event_date
        ORDER BY event_date
    """)

    return result.result_rows


def test_failure_before_publication(
    environment,
    client,
    clean_database,
):
    before = get_target_snapshot(client)

    failed = run_loader(
        environment,
        {
            "SIMULATE_LOADING_FAILURE_BEFORE_PUBLISH": "1",
        },
    )

    assert failed.returncode == 1

    assert (
        "Simulated failure before ClickHouse publication"
        in failed.stderr
    )

    assert get_target_snapshot(client) == before

    assert get_checkpoints(environment) == []

    assert_staging_empty(client)

    recovered = run_loader(environment)

    assert_success(recovered)

    assert len(get_event_ids(client)) == 4
    assert len(get_checkpoints(environment)) == 2

    assert_staging_empty(client)


def test_failure_before_checkpoint(
    environment,
    client,
    clean_database,
):
    failed = run_loader(
        environment,
        {
            "SIMULATE_LOADING_FAILURE_BEFORE_CHECKPOINT": "1",
        },
    )

    assert failed.returncode == 1

    assert (
        "Simulated failure before loading checkpoint"
        in failed.stderr
    )

    # First partition published, but not checkpointed.
    assert get_event_ids(client) == [
        "test-001",
        "test-002",
    ]

    assert get_checkpoints(environment) == []

    before_recovery = get_target_snapshot(client)

    assert_staging_empty(client)

    recovered = run_loader(environment)

    assert_success(recovered)

    after_recovery = get_target_snapshot(client)

    # Replaying the first partition preserves its content.
    assert after_recovery[0] == before_recovery[0]

    assert get_event_ids(client) == [
        "test-001",
        "test-002",
        "test-003",
        "test-004",
    ]

    assert len(get_checkpoints(environment)) == 2

    assert_staging_empty(client)


def test_abrupt_process_termination(
    environment,
    client,
    clean_database,
):
    crashed = run_loader(
        environment,
        {
            "SIMULATE_LOADING_CRASH": "1",
        },
    )

    assert crashed.returncode == 99

    assert get_event_ids(client) == [
        "test-001",
        "test-002",
    ]

    assert get_checkpoints(environment) == []

    before_recovery = get_target_snapshot(client)

    # Abrupt termination bypasses finally blocks.
    staging_count = client.command(
        f"SELECT count() FROM {TEST_STAGING}"
    )

    assert int(staging_count) == 2

    recovered = run_loader(environment)

    assert_success(recovered)

    assert len(get_event_ids(client)) == 4

    assert len(get_checkpoints(environment)) == 2

    assert get_target_snapshot(client)[0] == (
        before_recovery[0]
    )

    assert_staging_empty(client)


def test_missing_partition_is_repaired(
    environment,
    client,
    clean_database,
):
    initial = run_loader(environment)

    assert_success(initial)

    before = get_target_snapshot(client)

    client.command(f"""
        ALTER TABLE {TEST_TARGET}
        DROP PARTITION '2026-11-02'
    """)

    assert get_event_ids(client) == [
        "test-001",
        "test-002",
    ]

    recovered = run_loader(environment)

    assert_success(recovered)

    assert "Partitions to repair: 1" in recovered.stdout

    assert "Partitions loaded: 1" in recovered.stdout

    assert "Partitions skipped: 1" in recovered.stdout

    assert get_target_snapshot(client) == before

    assert len(get_checkpoints(environment)) == 2

    assert_staging_empty(client)


def test_stale_staging_is_cleaned(
    environment,
    client,
    clean_database,
):
    initial = run_loader(environment)

    assert_success(initial)

    before_events = get_target_snapshot(client)
    before_checkpoints = get_checkpoints(environment)

    # Simulate staging data left by an interrupted run.
    client.command(f"""
        INSERT INTO {TEST_STAGING}
        SELECT *
        FROM {TEST_TARGET}
        WHERE event_date = '2026-11-02'
    """)

    assert int(client.command(
        f"SELECT count() FROM {TEST_STAGING}"
    )) == 2

    recovered = run_loader(environment)

    assert_success(recovered)

    assert "Partitions loaded: 0" in recovered.stdout
    assert "Partitions skipped: 2" in recovered.stdout

    assert get_target_snapshot(client) == before_events

    assert get_checkpoints(environment) == (
        before_checkpoints
    )

    assert_staging_empty(client)


def append_silver_event(
    silver_path,
    source_date,
    destination_date,
    event_id,
):
    source_partition = (
        silver_path / f"event_date={source_date}"
    )

    files = sorted(
        source_partition.glob("*.parquet")
    )

    assert files

    source_table = pq.ParquetFile(
        files[0]
    ).read()

    assert source_table.num_rows > 0

    event = source_table.slice(
        0, 1
    ).to_pylist()[0]

    event["event_id"] = event_id
    event["event_type"] = "PushEvent"

    event["event_at"] = datetime.fromisoformat(
        f"{destination_date}T12:00:00"
    ).replace(tzinfo=timezone.utc)

    event["event_hour"] = 12
    event["action"] = None

    # Remove lifecycle attributes from the cloned
    # event so it represents a simple PushEvent.
    for name in event:
        if name.startswith(("issue_", "pr_")):
            event[name] = None

    new_table = pa.Table.from_pylist(
        [event],
        schema=source_table.schema,
    )

    destination = (
        silver_path / f"event_date={destination_date}"
    )

    destination.mkdir(
        parents=True,
        exist_ok=True,
    )

    output = destination / f"{event_id}.parquet"

    assert not output.exists()

    pq.write_table(
        new_table,
        output,
        compression="snappy",
    )


def test_modified_partition_is_reloaded(
    environment,
    client,
    clean_database,
    mutable_silver,
):
    initial = run_loader(environment)

    assert_success(initial)

    before = get_target_snapshot(client)
    before_checkpoints = get_checkpoints(
        environment
    )

    append_silver_event(
        silver_path=mutable_silver,
        source_date="2026-11-02",
        destination_date="2026-11-02",
        event_id="test-005",
    )

    result = run_loader(environment)

    assert_success(result)

    assert "Partitions loaded: 1" in result.stdout
    assert "Partitions skipped: 1" in result.stdout

    assert get_event_ids(client) == [
        "test-001",
        "test-002",
        "test-003",
        "test-004",
        "test-005",
    ]

    after = get_target_snapshot(client)

    # November 1 remains unchanged.
    assert after[0] == before[0]

    # November 2 now contains three records.
    assert after[1][1] == 3
    assert after[1][2] == 3

    after_checkpoints = get_checkpoints(
        environment
    )

    assert len(after_checkpoints) == 2

    assert after_checkpoints[0] == (
        before_checkpoints[0]
    )

    assert after_checkpoints[1] != (
        before_checkpoints[1]
    )

    assert_staging_empty(client)

    # Confirm the modified partition is not
    # loaded again on an unchanged execution.
    repeated = run_loader(environment)

    assert_success(repeated)

    assert "Partitions loaded: 0" in repeated.stdout

    assert get_target_snapshot(client) == after

    assert get_checkpoints(environment) == (
        after_checkpoints
    )


def test_new_partition_is_loaded(
    environment,
    client,
    clean_database,
    mutable_silver,
):
    initial = run_loader(environment)

    assert_success(initial)

    before = get_target_snapshot(client)

    before_checkpoints = get_checkpoints(
        environment
    )

    append_silver_event(
        silver_path=mutable_silver,
        source_date="2026-11-02",
        destination_date="2026-11-03",
        event_id="test-005",
    )

    result = run_loader(environment)

    assert_success(result)

    assert "Partitions loaded: 1" in result.stdout
    assert "Partitions skipped: 2" in result.stdout

    assert get_event_ids(client) == [
        "test-001",
        "test-002",
        "test-003",
        "test-004",
        "test-005",
    ]

    after = get_target_snapshot(client)

    assert len(after) == 3

    # Existing partitions remain unchanged.
    assert after[:2] == before

    assert str(after[2][0]) == "2026-11-03"
    assert after[2][1] == 1
    assert after[2][2] == 1

    after_checkpoints = get_checkpoints(
        environment
    )

    assert len(after_checkpoints) == 3

    assert after_checkpoints[:2] == (
        before_checkpoints
    )

    assert_staging_empty(client)

    repeated = run_loader(environment)

    assert_success(repeated)

    assert "Partitions loaded: 0" in repeated.stdout

    assert get_target_snapshot(client) == after


@pytest.fixture
def mutable_silver(tmp_path):
    source = TEST_SILVER_PATH.resolve()

    expected = (
        PROJECT_ROOT / "data/test/silver/events"
    ).resolve()

    assert source == expected
    assert source.is_dir()

    backup = tmp_path / "silver_backup"

    shutil.copytree(source, backup)

    try:
        yield source

    finally:
        shutil.rmtree(source)
        shutil.copytree(backup, source)

@pytest.fixture
def environment(tmp_path):
    config = dotenv_values(PROJECT_ROOT / ".env")

    assert config.get("CLICKHOUSE_TEST_USER") == TEST_USERNAME
    assert config.get("CLICKHOUSE_TEST_PASSWORD")

    env = os.environ.copy()

    env.update({
        "CLICKHOUSE_HOST": "127.0.0.1",
        "CLICKHOUSE_PORT": config.get(
            "CLICKHOUSE_PORT", "8123"
        ),
        "CLICKHOUSE_USER": TEST_USERNAME,
        "CLICKHOUSE_PASSWORD": config[
            "CLICKHOUSE_TEST_PASSWORD"
        ],
        "CLICKHOUSE_DB": TEST_DATABASE,
        "GEI_SILVER_PATH": str(TEST_SILVER_PATH),
        "GEI_SILVER_SERVER_PATH": TEST_SERVER_PATH,
        "GEI_LOADING_MANIFEST_PATH": str(
            tmp_path / "loading.db"
        ),
        "SIMULATE_LOADING_FAILURE_BEFORE_PUBLISH": "0",
        "SIMULATE_LOADING_FAILURE_BEFORE_CHECKPOINT": "0",
        "SIMULATE_LOADING_CRASH": "0",
    })

    return env


@pytest.fixture
def client(environment):
    connection = clickhouse_connect.get_client(
        host=environment["CLICKHOUSE_HOST"],
        port=int(environment["CLICKHOUSE_PORT"]),
        username=environment["CLICKHOUSE_USER"],
        password=environment["CLICKHOUSE_PASSWORD"],
        database=environment["CLICKHOUSE_DB"],
    )

    try:
        # Safety checks before any destructive operation.
        assert connection.command(
            "SELECT currentUser()"
        ) == TEST_USERNAME

        assert connection.command(
            "SELECT currentDatabase()"
        ) == TEST_DATABASE

        yield connection

    finally:
        connection.close()


@pytest.fixture
def clean_database(client):
    # Only explicitly named test tables are modified.
    client.command(
        f"TRUNCATE TABLE {TEST_STAGING}"
    )

    client.command(
        f"TRUNCATE TABLE {TEST_TARGET}"
    )

    try:
        yield

    finally:
        client.command(
            f"TRUNCATE TABLE {TEST_STAGING}"
        )

        client.command(
            f"TRUNCATE TABLE {TEST_TARGET}"
        )


def run_loader(environment, overrides=None):
    env = environment.copy()

    if overrides:
        env.update(overrides)

    # Fail closed if test configuration is incorrect.
    assert env["CLICKHOUSE_DB"] == TEST_DATABASE
    assert env["CLICKHOUSE_USER"] == TEST_USERNAME

    assert env["GEI_SILVER_SERVER_PATH"] == TEST_SERVER_PATH

    assert Path(
        env["GEI_SILVER_PATH"]
    ).resolve() == TEST_SILVER_PATH.resolve()

    assert Path(
        env["GEI_LOADING_MANIFEST_PATH"]
    ).resolve() != (
        PROJECT_ROOT / "data/metadata/loading.db"
    ).resolve()

    return subprocess.run(
        [
            sys.executable,
            "-m",
            "github_engineering_intelligence.loading.incremental",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def assert_success(result):
    assert result.returncode == 0, (
        f"STDOUT:\n{result.stdout}\n"
        f"STDERR:\n{result.stderr}"
    )


def get_event_ids(client):
    result = client.query(f"""
        SELECT event_id
        FROM {TEST_TARGET}
        ORDER BY event_id
    """)

    return [
        row[0]
        for row in result.result_rows
    ]


def get_checkpoints(environment):
    path = environment["GEI_LOADING_MANIFEST_PATH"]

    with sqlite3.connect(path) as connection:
        return connection.execute("""
            SELECT *
            FROM loading_manifest
            ORDER BY event_date
        """).fetchall()


def assert_staging_empty(client):
    assert int(client.command(
        f"SELECT count() FROM {TEST_STAGING}"
    )) == 0


def test_initial_synchronization(
    environment,
    client,
    clean_database,
):
    result = run_loader(environment)

    assert_success(result)

    assert get_event_ids(client) == [
        "test-001",
        "test-002",
        "test-003",
        "test-004",
    ]

    checkpoints = get_checkpoints(environment)

    assert len(checkpoints) == 2

    assert "Partitions loaded: 2" in result.stdout

    assert_staging_empty(client)


def test_unchanged_partitions_are_skipped(
    environment,
    client,
    clean_database,
):
    first = run_loader(environment)

    assert_success(first)

    before_events = get_event_ids(client)
    before_checkpoints = get_checkpoints(environment)

    second = run_loader(environment)

    assert_success(second)

    assert "Partitions loaded: 0" in second.stdout
    assert "Partitions skipped: 2" in second.stdout

    assert get_event_ids(client) == before_events

    assert get_checkpoints(
        environment
    ) == before_checkpoints

    assert_staging_empty(client)

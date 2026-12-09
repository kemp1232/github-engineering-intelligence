"""Parse one bronze archive into typed Silver rows inside DuckDB.

Lines are read as single VARCHAR values (no CSV quoting/escaping) and numbered in file order
(``source_line``, 1-based, blank lines count but are skipped, like Spark). Each non-blank
line becomes one row: valid rows have ``rejection_reason IS NULL``; the others carry the
first matching legacy reason, and malformed lines keep their raw text in ``corrupt_record``.
"""

from __future__ import annotations

import gzip
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import duckdb

from github_engineering_intelligence.silver.quality import REJECTION_SQL
from github_engineering_intelligence.silver.schema import (
    QUARANTINE_EXTRA,
    SILVER_COLUMNS,
    silver_table_ddl,
)


@dataclass(frozen=True)
class ParseStats:
    raw: int
    valid: int
    quarantined: int
    event_dates: list[str]


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# (column, JSON path, conversion). All paths are extracted with ONE json_extract_string
# call per line: extracting fields one by one re-parses the document per field and, on
# real archives (lines up to ~1 MB), exceeded a 1 GB memory limit.
FIELDS: list[tuple[str, str, str]] = [
    ("event_id", "$.id", "text"),
    ("event_type", "$.type", "text"),
    ("event_at", "$.created_at", "ts"),
    ("is_public", "$.public", "bool"),
    ("actor_id", "$.actor.id", "big"),
    ("actor_login", "$.actor.login", "text"),
    ("repo_id", "$.repo.id", "big"),
    ("repo_name", "$.repo.name", "text"),
    ("org_id", "$.org.id", "big"),
    ("org_login", "$.org.login", "text"),
    ("action", "$.payload.action", "text"),
    ("issue_id", "$.payload.issue.id", "big"),
    ("issue_number", "$.payload.issue.number", "big"),
    ("issue_state", "$.payload.issue.state", "text"),
    ("issue_created_at", "$.payload.issue.created_at", "ts"),
    ("issue_closed_at", "$.payload.issue.closed_at", "ts"),
    ("pr_id", "$.payload.pull_request.id", "big"),
    ("pr_number", "$.payload.pull_request.number", "big"),
    ("pr_state", "$.payload.pull_request.state", "text"),
    ("pr_merged", "$.payload.pull_request.merged", "bool"),
    ("pr_created_at", "$.payload.pull_request.created_at", "ts"),
    ("pr_closed_at", "$.payload.pull_request.closed_at", "ts"),
    ("pr_merged_at", "$.payload.pull_request.merged_at", "ts"),
]

_CONVERSIONS = {
    "text": "{v}",
    "ts": "TRY_CAST({v} AS TIMESTAMPTZ)::TIMESTAMP",
    "big": "TRY_CAST({v} AS BIGINT)",
    "bool": "TRY_CAST({v} AS BOOLEAN)",
}

EXTRACT_ALL = "json_extract_string(doc, [" + ", ".join(f"'{path}'" for _, path, _ in FIELDS) + "])"

FLATTEN_SELECT = ",\n    ".join(
    _CONVERSIONS[kind].format(v=f"v[{index}]") + f" AS {name}"
    for index, (name, _, kind) in enumerate(FIELDS, start=1)
)


# DuckDB sizes its read buffer from max_line_size; 16 MiB lines with a 32 MiB buffer keep
# memory bounded. Longer lines (none observed; max ~1 MB) fail the CSV reader and are then
# read by the Python fallback, which has no line limit.
MAX_LINE_BYTES = 16 * 1024 * 1024
READ_BUFFER_BYTES = 32 * 1024 * 1024


def _stage_lines_sql(path: Path) -> str:
    return (
        "CREATE OR REPLACE TEMP TABLE _gei_lines AS "
        f"SELECT raw, row_number() OVER () AS source_line FROM read_csv({_quote(str(path))}, "
        "columns = {'raw': 'VARCHAR'}, header = false, delim = '\\x1e', quote = '', "
        "escape = '', auto_detect = false, compression = 'gzip', "
        f"max_line_size = {MAX_LINE_BYTES}, buffer_size = {READ_BUFFER_BYTES}, "
        "parallel = false)"
    )


def _stage_lines_python(con: duckdb.DuckDBPyConnection, path: Path) -> None:
    """Fallback reader for lines DuckDB's CSV reader cannot take as one column."""
    con.execute("CREATE OR REPLACE TEMP TABLE _gei_lines (raw VARCHAR, source_line BIGINT)")
    rows = []
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="\n") as handle:
        for number, line in enumerate(handle, start=1):
            rows.append((line.rstrip("\n").rstrip("\r"), number))
    if rows:
        con.executemany("INSERT INTO _gei_lines VALUES (?, ?)", rows)


# The JSON cast is materialised once per line. Inlining it into every field extraction
# multiplied memory by the number of fields on archives with very long lines.
STAGE_DOCS_SQL = """
    CREATE OR REPLACE TEMP TABLE _gei_docs AS
    SELECT source_line, raw,
        CASE WHEN json_valid(raw)
             THEN CASE WHEN json_type(raw::JSON) = 'OBJECT' THEN raw::JSON END
        END AS doc
    FROM _gei_lines
    WHERE raw IS NOT NULL AND trim(raw) <> ''
"""


def _insert_sql(table: str, archive_hour: datetime, source_file: str) -> str:
    columns = ", ".join(name for name, _ in SILVER_COLUMNS + QUARANTINE_EXTRA)
    return f"""
        INSERT INTO {table} ({columns})
        WITH extracted AS (
            SELECT source_line, doc, CASE WHEN doc IS NULL THEN raw END AS corrupt_record,
                {EXTRACT_ALL} AS v
            FROM _gei_docs
        ),
        flat AS (
            SELECT source_line, doc, corrupt_record,
                {FLATTEN_SELECT}
            FROM extracted
        )
        SELECT
            event_id, event_type, event_at, is_public, actor_id, actor_login, repo_id,
            repo_name, org_id, org_login, action, issue_id, issue_number, issue_state,
            issue_created_at, issue_closed_at, pr_id, pr_number, pr_state, pr_merged,
            pr_created_at, pr_closed_at, pr_merged_at,
            {_quote(source_file)} AS source_file,
            CAST(event_at AS DATE) AS event_date,
            CAST(hour(event_at) AS INTEGER) AS event_hour,
            TIMESTAMP {_quote(archive_hour.strftime("%Y-%m-%d %H:%M:%S"))} AS archive_hour,
            source_line,
            corrupt_record,
            {REJECTION_SQL} AS rejection_reason
        FROM flat
    """


def load_archive(
    con: duckdb.DuckDBPyConnection,
    path: Path,
    *,
    archive_hour: datetime,
    source_file: str,
    table: str,
) -> ParseStats:
    """Append every non-blank line of ``path`` to ``table`` and return its counts."""
    con.execute(silver_table_ddl(table, quarantine_columns=True))
    try:
        try:
            con.execute(_stage_lines_sql(path))
        except duckdb.InvalidInputException:
            _stage_lines_python(con, path)
        con.execute(STAGE_DOCS_SQL)
        con.execute("DROP TABLE _gei_lines")
        con.execute(_insert_sql(table, archive_hour, source_file))  # single atomic statement
    finally:
        con.execute("DROP TABLE IF EXISTS _gei_lines")
        con.execute("DROP TABLE IF EXISTS _gei_docs")
    row = con.execute(
        f"""
        SELECT count(*),
               count(*) FILTER (WHERE rejection_reason IS NULL),
               count(*) FILTER (WHERE rejection_reason IS NOT NULL)
        FROM {table} WHERE source_file = ?
        """,
        [source_file],
    ).fetchone()
    dates = con.execute(
        f"SELECT DISTINCT CAST(event_date AS VARCHAR) FROM {table} "
        "WHERE source_file = ? AND rejection_reason IS NULL ORDER BY 1",
        [source_file],
    ).fetchall()
    assert row is not None
    raw, valid, quarantined = (int(v) for v in row)
    if raw != valid + quarantined:
        raise RuntimeError(f"{source_file}: raw {raw} != valid {valid} + quarantined {quarantined}")
    return ParseStats(raw, valid, quarantined, [d[0] for d in dates])

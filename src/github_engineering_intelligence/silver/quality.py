"""Silver quality rules: first-match rejection reasons and deterministic deduplication."""

from __future__ import annotations

from github_engineering_intelligence.silver.schema import column_list

# Ported from transformations/quality.py:16-63 (first match wins). ``doc`` is the parsed
# JSON object, NULL when the line is not valid JSON or not an object.
REJECTION_SQL = """
CASE
    WHEN doc IS NULL THEN 'malformed_json'
    WHEN event_id IS NULL OR trim(event_id) = '' THEN 'missing_event_id'
    WHEN event_type IS NULL OR trim(event_type) = '' THEN 'missing_event_type'
    WHEN event_at IS NULL THEN 'invalid_event_timestamp'
    WHEN repo_id IS NULL THEN 'missing_repo_id'
    WHEN repo_name IS NULL OR trim(repo_name) = '' THEN 'missing_repo_name'
    WHEN actor_id IS NULL THEN 'missing_actor_id'
    ELSE NULL
END
"""

# Deterministic dedup (fixes the legacy dropDuplicates without tie-break): the earliest
# archive hour wins, then the earliest line within that archive.
DEDUP_ORDER = "archive_hour, source_line"


def dedup_sql(source: str) -> str:
    """Rows of ``source`` with ``dup_rank`` (1 = winner, >1 = duplicate)."""
    return (
        f"SELECT {column_list()}, "
        f"row_number() OVER (PARTITION BY event_id ORDER BY {DEDUP_ORDER}) AS dup_rank "
        f"FROM {source}"
    )

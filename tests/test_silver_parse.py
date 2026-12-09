from datetime import date, datetime

import pytest
from helpers.bronze_factory import make_event, write_archive

from github_engineering_intelligence.silver.duck import connect
from github_engineering_intelligence.silver.parse import load_archive
from github_engineering_intelligence.silver.schema import COLUMN_NAMES, REJECTION_REASONS

HOUR = datetime(2026, 11, 1, 0)


@pytest.fixture
def con(settings):
    connection = connect(settings)
    yield connection
    connection.close()


def parse(con, tmp_path, lines, name="2026-11-01-0.json.gz"):
    path = write_archive(tmp_path / name, lines)
    stats = load_archive(con, path, archive_hour=HOUR, source_file=name, table="parsed")
    return stats


def rows(con, where="TRUE"):
    cursor = con.execute(f"SELECT * FROM parsed WHERE {where} ORDER BY source_line")
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def test_flatten_nested_fields(con, tmp_path):
    event = make_event(
        id="e1",
        type="PullRequestEvent",
        **{
            "payload.action": "merged",
            "payload.pull_request": {"id": 77, "number": 5},
            "payload.issue": {
                "id": 9,
                "number": 3,
                "state": "closed",
                "created_at": "2026-10-30T10:00:00Z",
                "closed_at": "2026-11-01T00:05:00Z",
            },
        },
    )
    stats = parse(con, tmp_path, [event])
    assert (stats.raw, stats.valid, stats.quarantined) == (1, 1, 0)
    row = rows(con)[0]
    assert list(row)[: len(COLUMN_NAMES)] == COLUMN_NAMES
    assert row["event_id"] == "e1" and row["event_type"] == "PullRequestEvent"
    assert (row["actor_id"], row["actor_login"]) == (1, "alice")
    assert (row["repo_id"], row["repo_name"]) == (10, "acme/widgets")
    assert (row["org_id"], row["org_login"]) == (100, "acme")
    assert row["action"] == "merged" and row["is_public"] is True
    assert (row["pr_id"], row["pr_number"]) == (77, 5)
    assert row["pr_merged"] is None and row["pr_state"] is None and row["pr_merged_at"] is None
    assert (row["issue_id"], row["issue_number"], row["issue_state"]) == (9, 3, "closed")
    assert row["issue_created_at"] == datetime(2026, 10, 30, 10, 0)
    assert row["issue_closed_at"] == datetime(2026, 11, 1, 0, 5)
    assert row["rejection_reason"] is None and row["corrupt_record"] is None


def test_numeric_event_id_and_missing_org(con, tmp_path):
    parse(con, tmp_path, [make_event(id=123, org=...)])
    row = rows(con)[0]
    assert row["event_id"] == "123" and row["org_id"] is None and row["org_login"] is None


def test_timestamp_utc_conversion(con, tmp_path):
    parse(con, tmp_path, [make_event(created_at="2026-11-01T23:30:00-02:00")])
    row = rows(con)[0]
    assert row["event_at"] == datetime(2026, 11, 2, 1, 30)
    assert row["event_date"] == date(2026, 11, 2) and row["event_hour"] == 1


def test_blank_lines_skipped(con, tmp_path):
    stats = parse(con, tmp_path, [make_event(id="a"), "", "   ", make_event(id="b")])
    assert (stats.raw, stats.valid, stats.quarantined) == (2, 2, 0)
    assert [r["source_line"] for r in rows(con)] == [1, 4]


def test_malformed_json_quarantined(con, tmp_path):
    stats = parse(con, tmp_path, [make_event(id="ok"), '{"id": "x", "type": ', "plain text"])
    assert (stats.raw, stats.valid, stats.quarantined) == (3, 1, 2)
    bad = rows(con, "rejection_reason IS NOT NULL")
    assert [r["rejection_reason"] for r in bad] == ["malformed_json", "malformed_json"]
    assert bad[0]["corrupt_record"] == '{"id": "x", "type": '
    assert bad[1]["corrupt_record"] == "plain text"


def test_non_object_json_malformed(con, tmp_path):
    stats = parse(con, tmp_path, ["[1, 2]", '"text"', "42", "null"])
    assert stats.quarantined == 4
    assert {r["rejection_reason"] for r in rows(con)} == {"malformed_json"}


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"id": " "}, "missing_event_id"),
        ({"id": ..., "type": ...}, "missing_event_id"),
        ({"type": "", "created_at": "bad"}, "missing_event_type"),
        ({"created_at": "not a date", "repo": ...}, "invalid_event_timestamp"),
        ({"repo.id": None, "repo.name": ""}, "missing_repo_id"),
        ({"repo.name": "  ", "actor": ...}, "missing_repo_name"),
        ({"actor.id": None}, "missing_actor_id"),
    ],
)
def test_rule_precedence_each_reason(con, tmp_path, overrides, reason):
    stats = parse(con, tmp_path, [make_event(**overrides)])
    assert stats.quarantined == 1 and stats.valid == 0
    assert rows(con)[0]["rejection_reason"] == reason


def test_all_reasons_covered():
    assert REJECTION_REASONS == (
        "malformed_json",
        "missing_event_id",
        "missing_event_type",
        "invalid_event_timestamp",
        "missing_repo_id",
        "missing_repo_name",
        "missing_actor_id",
    )


def test_event_date_and_hour_derived(con, tmp_path):
    stats = parse(
        con,
        tmp_path,
        [
            make_event(created_at="2026-10-31T23:59:59Z"),
            make_event(created_at="2026-11-01T07:00:00Z"),
            make_event(created_at="bad", id="q"),
        ],
    )
    assert stats.event_dates == ["2026-10-31", "2026-11-01"]  # valid rows only
    got = [(r["event_date"], r["event_hour"]) for r in rows(con, "rejection_reason IS NULL")]
    assert got == [(date(2026, 10, 31), 23), (date(2026, 11, 1), 7)]


def test_source_file_and_line(con, tmp_path):
    lines = [make_event(id=str(i)) for i in range(5)]
    parse(con, tmp_path, lines, name="2026-11-01-0.json.gz")
    result = rows(con)
    assert [r["source_line"] for r in result] == [1, 2, 3, 4, 5]
    assert [r["event_id"] for r in result] == ["0", "1", "2", "3", "4"]
    assert {r["source_file"] for r in result} == {"2026-11-01-0.json.gz"}
    assert {r["archive_hour"] for r in result} == {HOUR}


def test_special_characters_preserved(con, tmp_path):
    login = 'we"ird,\tlogin\\with ü and   sep'
    parse(con, tmp_path, [make_event(**{"actor.login": login, "repo.name": "a/b,c"})])
    row = rows(con)[0]
    assert row["actor_login"] == login and row["repo_name"] == "a/b,c"


def test_line_longer_than_reader_limit_uses_fallback(con, tmp_path, monkeypatch):
    from github_engineering_intelligence.silver import parse as parse_module

    monkeypatch.setattr(parse_module, "MAX_LINE_BYTES", 2048)
    long_login = "x" * 5000
    lines = [make_event(id="short"), make_event(**{"actor.login": long_login})]
    stats = parse(con, tmp_path, lines)
    assert (stats.raw, stats.valid) == (2, 2)
    assert [r["source_line"] for r in rows(con)] == [1, 2]
    assert rows(con)[1]["actor_login"] == long_login


def test_record_separator_character_uses_fallback(con, tmp_path):
    login = "sep\x1einside"
    stats = parse(con, tmp_path, [make_event(**{"actor.login": login}), make_event()])
    assert stats.valid == 2
    assert rows(con)[0]["actor_login"] == login

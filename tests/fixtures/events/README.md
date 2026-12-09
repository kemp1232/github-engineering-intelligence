# Hand-crafted GH Archive fixture events

One JSON event per line, one file per archive hour (`YYYY-MM-DD-H.jsonl`), covering three
days that cross a Monday (2026-11-08 to 2026-11-10). Cases: a bot-opened PR, PR
opened/merged/closed/reopened (merge via `action = 'merged'`), issues with created_at /
closed_at, a cross-archive duplicate event id (9006), a malformed line, an event without
repo id, events without PR / issue ids, stars, a fork and a bot release.

`gei fixtures bronze --kind events --out DIR` writes them as `.json.gz` archives.

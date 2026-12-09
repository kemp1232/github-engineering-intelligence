"""Build small GH Archive style events and gzip JSON-lines archives for tests."""

from __future__ import annotations

import copy
import gzip
import itertools
import json
from pathlib import Path
from typing import Any

_ids = itertools.count(1000)


def make_event(**overrides: Any) -> dict:
    """A valid event. Overrides use dotted keys for nesting, e.g. ``{"repo.id": None}``.

    A value of ``...`` (Ellipsis) deletes the key.
    """
    event: dict[str, Any] = {
        "id": str(next(_ids)),
        "type": "PushEvent",
        "created_at": "2026-11-01T00:10:00Z",
        "public": True,
        "actor": {"id": 1, "login": "alice"},
        "repo": {"id": 10, "name": "acme/widgets"},
        "org": {"id": 100, "login": "acme"},
        "payload": {},
    }
    for dotted, value in overrides.items():
        parts = dotted.replace("__", ".").split(".")
        target = event
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        if value is ...:
            target.pop(parts[-1], None)
        else:
            target[parts[-1]] = copy.deepcopy(value)
    return event


def write_archive(path: Path, lines: list[str | dict]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join((json.dumps(line) if isinstance(line, dict) else line) + "\n" for line in lines)
    with gzip.open(path, "wb") as handle:
        handle.write(text.encode("utf-8"))
    return path


def archive_name(year: int, month: int, day: int, hour: int) -> str:
    return f"{year:04d}-{month:02d}-{day:02d}-{hour}.json.gz"

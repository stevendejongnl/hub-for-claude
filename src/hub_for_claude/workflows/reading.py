"""Small readers shared by the workflow modules."""

import json
from datetime import datetime
from pathlib import Path

PREVIEW_CHARACTERS = 400


def parse_line(line):
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    return entry if isinstance(entry, dict) else None


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_json_lines(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return [entry for entry in (parse_line(line) for line in text.splitlines()) if entry is not None]


def shorten(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def preview_of(value):
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return shorten(text, PREVIEW_CHARACTERS)


def milliseconds(timestamp):
    """`2026-12-15T11:27:41.244Z` to milliseconds since 1970, or None."""
    try:
        return int(datetime.fromisoformat(str(timestamp).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None

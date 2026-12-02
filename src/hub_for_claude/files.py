"""Read and edit instruction files that live outside the memory notes."""

import html

from hub_for_claude.catalog import StaleEdit, age_in_days, isoformat, json_safe, render_body
from hub_for_claude.notes import parse_text, read_text

EDITABLE_KINDS = {"instructions", "rule", "command", "agent"}
MAXIMUM_BYTES = 512 * 1024


def file_record(path, kind, label=None):
    stat = path.stat()
    return {
        "path": str(path),
        "label": label or path.name,
        "kind": kind,
        "size": stat.st_size,
        "modified": isoformat(stat.st_mtime_ns),
        "age_days": age_in_days(stat.st_mtime),
        "editable": kind in EDITABLE_KINDS,
    }


def rendered_html(path, raw):
    if path.suffix.lower() != ".md":
        return f"<pre>{html.escape(raw)}</pre>"
    parsed = parse_text(raw)
    return render_body(parsed.body, {})


def read_file(path, kind):
    if path.stat().st_size > MAXIMUM_BYTES:
        raise ValueError("file is too large to show")
    raw = read_text(path)
    record = file_record(path, kind)
    front_matter = json_safe(parse_text(raw).front_matter)
    record.update(
        raw=raw, html=rendered_html(path, raw), modified_ns=path.stat().st_mtime_ns, front_matter=front_matter
    )
    return record


def write_file(path, kind, raw, expected_modified_ns):
    if kind not in EDITABLE_KINDS:
        raise ValueError("this file is shown read-only")
    if path.stat().st_mtime_ns != expected_modified_ns:
        raise StaleEdit("the file changed on disk since you opened it")
    path.write_text(raw, encoding="utf-8")
    return path.stat().st_mtime_ns

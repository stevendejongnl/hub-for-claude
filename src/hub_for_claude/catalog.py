"""List, read, write and delete memory notes across accounts and the bank."""

import html
import json
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import markdown

from hub_for_claude.notes import metadata_of, parse_text, read_text, type_of
from hub_for_claude.sync import (
    SHARED_ACCOUNT,
    drop_index_entry,
    local_notes,
    note_files,
    safe_name,
    sync_all,
)

WIKI_LINK_PATTERN = re.compile(r"\[\[([^\]\n]+)\]\]")
JAVASCRIPT_HREF_PATTERN = re.compile(r'href="\s*javascript:[^"]*"', re.IGNORECASE)


class StaleEdit(Exception):
    """The file changed on disk after the editor loaded it."""


def resolve_path(layout, account, slug, filename):
    slug = safe_name(slug)
    filename = safe_name(filename)
    if not filename.endswith(".md"):
        raise ValueError("not a markdown note")
    if account == SHARED_ACCOUNT:
        return layout.bank_dir(slug) / filename
    if account not in layout.account_names():
        raise ValueError(f"unknown account: {account}")
    return layout.memory_dir(account, slug) / filename


def isoformat(timestamp_ns):
    moment = datetime.fromtimestamp(timestamp_ns / 1e9, tz=timezone.utc)
    return moment.strftime("%Y-%m-%d %H:%M")


def age_in_days(timestamp):
    return int((time.time() - timestamp) // 86400)


def summarize(account, slug, path):
    parsed = parse_text(read_text(path))
    metadata = metadata_of(parsed.front_matter)
    return {
        "account": account,
        "slug": slug,
        "filename": path.name,
        "name": str(parsed.front_matter.get("name", path.stem)),
        "description": " ".join(str(parsed.front_matter.get("description", "")).split()),
        "type": type_of(parsed.front_matter, path.name),
        "scope": metadata.get("scope") or "local",
        "modified": isoformat(path.stat().st_mtime_ns),
        "age_days": age_in_days(path.stat().st_mtime),
        "valid": parsed.valid,
    }


def account_summaries(layout, account):
    summaries = []
    for slug in layout.account_slugs(account):
        directory = layout.memory_dir(account, slug)
        summaries.extend(summarize(account, slug, path) for path in local_notes(layout, directory))
    return summaries


def bank_summaries(layout):
    summaries = []
    for slug in layout.bank_slugs():
        summaries.extend(
            summarize(SHARED_ACCOUNT, slug, path) for path in note_files(layout.bank_dir(slug))
        )
    return summaries


def list_notes(layout):
    summaries = bank_summaries(layout)
    for account in layout.account_names():
        summaries.extend(account_summaries(layout, account))
    return sorted(summaries, key=lambda item: (item["slug"], item["account"], item["filename"]))


def sibling_notes(layout, account, slug):
    directories = [layout.bank_dir(slug)]
    if account != SHARED_ACCOUNT:
        directories.append(layout.memory_dir(account, slug))
    return [path for directory in directories for path in note_files(directory)]


def link_targets(layout, account, slug):
    targets = {}
    for path in sibling_notes(layout, account, slug):
        parsed = parse_text(read_text(path))
        is_bank = path.parent == layout.bank_dir(slug)
        target_account = SHARED_ACCOUNT if is_bank else account
        reference = {"account": target_account, "slug": slug, "filename": path.name}
        targets[str(parsed.front_matter.get("name", path.stem))] = reference
        targets.setdefault(path.stem, reference)
    return targets


def build_renderer():
    renderer = markdown.Markdown(extensions=["fenced_code", "tables", "sane_lists"])
    renderer.preprocessors.deregister("html_block")
    renderer.inlinePatterns.deregister("html")
    return renderer


def wiki_link_html(match, targets):
    name = match.group(1)
    target = targets.get(html.unescape(name))
    if target is None:
        return f'<span class="note-link missing">[[{name}]]</span>'
    attributes = " ".join(f'data-{key}="{html.escape(value)}"' for key, value in target.items())
    return f'<a href="#" class="note-link" {attributes}>{name}</a>'


LIST_ITEM_PATTERN = re.compile(r"^\s*(?:[-*+]|\d+\.)\s")
FENCE_PATTERN = re.compile(r"^\s*(?:```|~~~)")


def needs_blank_line(previous, line):
    if not LIST_ITEM_PATTERN.match(line) or not previous.strip():
        return False
    return not LIST_ITEM_PATTERN.match(previous) and not previous.startswith((" ", "\t"))


def space_list_items(body):
    """Python-Markdown wants a blank line before a list; notes often omit it."""
    lines = []
    inside_fence = False
    for line in body.split("\n"):
        inside_fence = inside_fence != bool(FENCE_PATTERN.match(line))
        if lines and not inside_fence and needs_blank_line(lines[-1], line):
            lines.append("")
        lines.append(line)
    return "\n".join(lines)


def render_body(body, targets):
    rendered = build_renderer().convert(space_list_items(body))
    rendered = JAVASCRIPT_HREF_PATTERN.sub('href="#"', rendered)
    return WIKI_LINK_PATTERN.sub(lambda match: wiki_link_html(match, targets), rendered)


def json_safe(value):
    """YAML dates and timestamps are not JSON; show them as text."""
    return json.loads(json.dumps(value, default=str))


def read_note(layout, account, slug, filename):
    path = resolve_path(layout, account, slug, filename)
    raw = read_text(path)
    parsed = parse_text(raw)
    targets = link_targets(layout, account, slug)
    note = summarize(account, slug, path)
    note.update(
        raw=raw,
        html=render_body(parsed.body, targets),
        modified_ns=path.stat().st_mtime_ns,
        front_matter=json_safe(parsed.front_matter),
    )
    return note


def write_note(layout, account, slug, filename, raw, expected_modified_ns):
    path = resolve_path(layout, account, slug, filename)
    if path.stat().st_mtime_ns != expected_modified_ns:
        raise StaleEdit("the note changed on disk since you opened it")
    if not parse_text(raw).valid:
        raise ValueError("front matter is missing or not valid YAML")
    path.write_text(raw, encoding="utf-8")
    if account == SHARED_ACCOUNT:
        sync_all(layout)
    return path.stat().st_mtime_ns


def delete_note(layout, trash_root, account, slug, filename):
    path = resolve_path(layout, account, slug, filename)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = Path(trash_root) / stamp / account / slug / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(destination))
    if account != SHARED_ACCOUNT:
        drop_index_entry(layout.memory_dir(account, slug), filename)
    sync_all(layout)
    return destination


def drop_dead_index_entries(layout, items):
    """Remove the index lines of notes that no longer exist. Only the items health reported are touched."""
    removed = 0
    for item in items:
        if item["kind"] != "index-without-file":
            continue
        memory_dir = layout.memory_dir(item["account"], item["slug"])
        if (memory_dir / item["filename"]).exists():
            continue
        removed += drop_index_entry(memory_dir, item["filename"])
    return removed

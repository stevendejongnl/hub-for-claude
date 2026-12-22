"""Find notes that may be stale, and fold one note into another.

Nothing here deletes for good. Removing a note moves it to the trash folder.
"""

import os
import re
from pathlib import Path

from hub_for_claude import catalog
from hub_for_claude.notes import parse_text, read_text
from hub_for_claude.paths import slug_directory
from hub_for_claude.sync import GENERIC_SLUG

DEFAULT_STALE_DAYS = 90
STALE_TYPES = ("project", "reference")
PATH_PATTERN = re.compile(r"`((?:~|/home|/mnt)/[^`\s]+)`")
REMOVAL_PATTERN = re.compile(r"\b(removed|deleted|retired|no longer|gone|dropped|replaced)\b", re.I)
GLOB_CHARACTERS = set("*<>{}$")
MAXIMUM_PATHS_SHOWN = 3
PEER_FILE = "peer-projects.txt"


def peer_slugs(layout):
    """Project folders that exist on another computer only, from peer-projects.txt in the config folder.

    The file has one project folder name per line. Empty lines and lines that start with # are ignored.
    A note of such a project cannot show a missing folder or a dead path here, so those two checks skip it."""
    try:
        text = (layout.config_directory / PEER_FILE).read_text(encoding="utf-8")
    except OSError:
        return set()
    lines = (line.strip() for line in text.splitlines())
    return {line for line in lines if line and not line.startswith("#")}


def missing_paths(text):
    if REMOVAL_PATTERN.search(text):
        return []
    found = [path.rstrip(".,:;)") for path in PATH_PATTERN.findall(text)]
    candidates = [path for path in found if not GLOB_CHARACTERS & set(path)]
    return sorted({path for path in candidates if not os.path.exists(os.path.expanduser(path))})


def reason(kind, detail):
    return {"kind": kind, "detail": detail}


def folder_reasons(slug, folder_cache):
    if slug == GENERIC_SLUG:
        return []
    if slug not in folder_cache:
        folder_cache[slug] = slug_directory(slug) is not None
    if folder_cache[slug]:
        return []
    return [reason("folder-missing", "no directory on disk matches this project folder")]


def age_reasons(note, stale_days):
    if note["type"] not in STALE_TYPES or note["age_days"] < stale_days:
        return []
    return [reason("old", f"{note['age_days']} days since the last edit")]


def path_reasons(layout, note):
    path = catalog.resolve_path(layout, note["account"], note["slug"], note["filename"])
    paths = missing_paths(read_text(path))
    if not paths:
        return []
    return [reason("dead-path", ", ".join(paths[:MAXIMUM_PATHS_SHOWN]))]


def find_candidates(layout, stale_days=DEFAULT_STALE_DAYS):
    folder_cache = {}
    peers = peer_slugs(layout)
    candidates = []
    for note in catalog.list_notes(layout):
        reasons = [] if note["slug"] in peers else folder_reasons(note["slug"], folder_cache)
        reasons += age_reasons(note, stale_days)
        reasons += [] if note["slug"] in peers else path_reasons(layout, note)
        if reasons:
            candidates.append({**note, "reasons": reasons})
    return sorted(candidates, key=lambda candidate: -candidate["age_days"])


def merged_text(keep_text, fold_name, fold_body):
    heading = f"## Merged from {fold_name}"
    return keep_text.rstrip("\n") + f"\n\n{heading}\n\n" + fold_body.strip("\n") + "\n"


def merge_notes(layout, trash_root, keep, fold):
    """Append the body of the fold note to the keep note, then move the fold note to the trash."""
    keep_path = catalog.resolve_path(layout, *keep)
    fold_path = catalog.resolve_path(layout, *fold)
    if keep_path.resolve() == fold_path.resolve():
        raise ValueError("choose two different notes")
    fold_parsed = parse_text(read_text(fold_path))
    fold_name = str(fold_parsed.front_matter.get("name", fold_path.stem))
    keep_path.write_text(merged_text(read_text(keep_path), fold_name, fold_parsed.body), encoding="utf-8")
    return catalog.delete_note(layout, Path(trash_root), *fold)

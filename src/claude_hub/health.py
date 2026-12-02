"""Checks that show problems in the memory notes and their indexes."""

import os
import re
from difflib import SequenceMatcher
from pathlib import Path

from claude_hub.notes import parse_text, read_text
from claude_hub.sync import (
    INDEX_NAME,
    SHARED_ACCOUNT,
    local_notes,
    note_files,
)

DEFAULT_WORK_TERMS = []
INDEX_LINK_PATTERN = re.compile(r"\]\(([^)\s]+\.md)\)")
SIMILARITY_THRESHOLD = 0.85
TYPE_PREFIX_PATTERN = re.compile(r"^(feedback|project|reference|user)[_-]")


def issue(kind, severity, account, slug, filename, detail):
    return {
        "kind": kind,
        "severity": severity,
        "account": account,
        "slug": slug,
        "filename": filename,
        "detail": detail,
    }


def terms_file_path():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_home / "claude-hub" / "work-terms.txt"


def load_work_terms(terms_file=None):
    terms_file = terms_file or terms_file_path()
    if not terms_file.is_file():
        return DEFAULT_WORK_TERMS
    lines = [line.strip() for line in terms_file.read_text().splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def dangling_links(layout, account, slug):
    memory_dir = layout.memory_dir(account, slug)
    broken = [
        path for path in memory_dir.iterdir() if path.is_symlink() and not path.exists()
    ]
    return [issue("dangling-link", "error", account, slug, p.name, "link target is gone") for p in broken]


def indexed_names(memory_dir):
    index_path = memory_dir / INDEX_NAME
    if not index_path.is_file():
        return set()
    return {name.removeprefix("./") for name in INDEX_LINK_PATTERN.findall(read_text(index_path))}


def index_issues(layout, account, slug):
    memory_dir = layout.memory_dir(account, slug)
    indexed = indexed_names(memory_dir)
    present = {path.name for path in note_files(memory_dir)}
    missing_from_index = [
        issue("not-indexed", "warning", account, slug, name, f"not listed in {INDEX_NAME}")
        for name in sorted(present - indexed)
    ]
    missing_files = [
        issue("index-without-file", "warning", account, slug, name, "listed in the index but missing")
        for name in sorted(indexed - present)
        if not name.startswith(("http", "/", ".."))
    ]
    return missing_from_index + missing_files


def unreadable_issues(layout, account, slug):
    broken = [
        path
        for path in local_notes(layout, layout.memory_dir(account, slug))
        if not parse_text(read_text(path)).valid
    ]
    detail = "front matter is missing or not valid YAML"
    return [issue("bad-front-matter", "warning", account, slug, path.name, detail) for path in broken]


def account_issues(layout, account):
    found = []
    for slug in layout.account_slugs(account):
        found.extend(dangling_links(layout, account, slug))
        found.extend(index_issues(layout, account, slug))
        found.extend(unreadable_issues(layout, account, slug))
    return found


def note_name(path):
    return str(parse_text(read_text(path)).front_matter.get("name", path.stem))


def similar(first, second):
    if first.name == second.name:
        return True
    if note_name(first) == note_name(second):
        return True
    first_stem = TYPE_PREFIX_PATTERN.sub("", first.stem)
    second_stem = TYPE_PREFIX_PATTERN.sub("", second.stem)
    return SequenceMatcher(None, first_stem, second_stem).ratio() >= SIMILARITY_THRESHOLD


def duplicate_pairs(layout, accounts, slug):
    first_account, second_account = accounts
    firsts = local_notes(layout, layout.memory_dir(first_account, slug))
    seconds = local_notes(layout, layout.memory_dir(second_account, slug))
    return [(a, b) for a in firsts for b in seconds if similar(a, b)]


def duplicate_issues(layout):
    accounts = layout.account_names()
    if len(accounts) != 2:
        return []
    found = []
    for slug in layout.all_slugs():
        for first, second in duplicate_pairs(layout, accounts, slug):
            detail = f"similar to {accounts[1]}/{second.name}"
            found.append(issue("near-duplicate", "info", accounts[0], slug, first.name, detail))
    return found


def work_term_hits(text, terms):
    return [term for term in terms if re.search(term, text, re.IGNORECASE)]


def work_term_issues(layout, terms):
    found = []
    for slug in layout.bank_slugs():
        for path in note_files(layout.bank_dir(slug)):
            hits = work_term_hits(read_text(path), terms)
            detail = "shared note mentions: " + ", ".join(hits)
            found.extend([issue("work-terms", "warning", SHARED_ACCOUNT, slug, path.name, detail)] if hits else [])
    return found


def run_health_checks(layout, terms=None):
    terms = terms if terms is not None else load_work_terms()
    found = []
    for account in layout.account_names():
        found.extend(account_issues(layout, account))
    found.extend(duplicate_issues(layout))
    found.extend(work_term_issues(layout, terms))
    return found

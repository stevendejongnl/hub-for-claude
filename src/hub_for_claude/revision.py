"""A cheap fingerprint of the files the page shows, so that it can tell when to refresh itself."""

import hashlib

from hub_for_claude.inventory import account_roots

ROOT_PATTERNS = (
    "CLAUDE.md",
    "settings.json",
    "plugins/installed_plugins.json",
    "plugins/known_marketplaces.json",
    "skills/*/SKILL.md",
    "commands/*.md",
    "agents/*.md",
)


def memory_directories(layout):
    for account in layout.account_names():
        for slug in layout.account_slugs(account):
            yield layout.memory_dir(account, slug)
    for slug in layout.bank_slugs():
        yield layout.bank_dir(slug)


def watched_files(layout):
    for directory in memory_directories(layout):
        yield from directory.glob("*.md")
    for root in account_roots(layout).values():
        for pattern in ROOT_PATTERNS:
            yield from root.glob(pattern)


def stamp(path):
    try:
        status = path.stat()
    except OSError:
        return f"{path}:gone"
    return f"{path}:{status.st_mtime_ns}:{status.st_size}"


def revision(layout):
    stamps = "\n".join(sorted(stamp(path) for path in watched_files(layout)))
    return hashlib.sha256(stamps.encode("utf-8")).hexdigest()[:16]

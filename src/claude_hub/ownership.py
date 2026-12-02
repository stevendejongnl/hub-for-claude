"""Which account owns a project.

You can say it per folder in `~/.config/claude-hub/project-accounts.txt`, one rule per line:

    work ~/workspace/company
    personal ~/workspace/personal

Without a rule, a project belongs to the accounts that keep something for it.
"""

import os
from pathlib import Path

from claude_hub.paths import sanitize
from claude_hub.sync import local_notes


def rules_file_path():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_home / "claude-hub" / "project-accounts.txt"


def folder_prefixes(folder):
    """The slugs of a folder, as written and with symlinks resolved."""
    path = Path(folder).expanduser()
    return {sanitize(str(path)), sanitize(str(path.resolve()))}


def parse_rule(line):
    account, folder = line.split(maxsplit=1)
    return [(prefix, account) for prefix in folder_prefixes(folder)]


def load_rules(rules_file=None):
    """Slug prefixes with their account, the longest first, so that the closest folder wins."""
    rules_file = rules_file or rules_file_path()
    if not rules_file.is_file():
        return []
    lines = [line.strip() for line in rules_file.read_text().splitlines()]
    usable = [line for line in lines if not line.startswith("#") and len(line.split(maxsplit=1)) == 2]
    pairs = [pair for line in usable for pair in parse_rule(line)]
    return sorted(pairs, key=lambda pair: -len(pair[0]))


def covers(prefix, slugs):
    return any(slug == prefix or slug.startswith(prefix + "-") for slug in slugs)


def owner(rules, slugs):
    return next((account for prefix, account in rules if covers(prefix, slugs)), None)


def has_local_notes(layout, account, slug):
    return bool(local_notes(layout, layout.memory_dir(account, slug)))


def has_sessions(layout, account, slug):
    return any((layout.account_dir(account) / "projects" / slug).glob("*.jsonl"))


def keeps_notes(layout, account, project):
    return any(has_local_notes(layout, account, slug) for slug in project["slugs"])


def keeps_anything(layout, account, project):
    if any(server["account"] == account for server in project["servers"]):
        return True
    if keeps_notes(layout, account, project):
        return True
    return any(has_sessions(layout, account, slug) for slug in project["slugs"])


def project_accounts(layout, project, rules):
    """The owner by rule, plus any account that keeps notes or a server there. Old sessions do not count then."""
    names = layout.account_names()
    owning = owner(rules, project["slugs"])
    if owning not in names:
        return [name for name in names if keeps_anything(layout, name, project)]
    with_server = {server["account"] for server in project["servers"]}
    return [name for name in names if name == owning or name in with_server or keeps_notes(layout, name, project)]

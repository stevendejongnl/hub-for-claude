"""Group everything that belongs to one project folder: instruction files, notes and MCP servers."""

from pathlib import Path

from hub_for_claude import catalog, ownership
from hub_for_claude.files import file_record
from hub_for_claude.inventory import account_roots, inventory_paths, read_json
from hub_for_claude.paths import sanitize, slug_directory
from hub_for_claude.sync import GENERIC_SLUG

INSTRUCTION_FILES = (
    "CLAUDE.md",
    "CLAUDE.local.md",
    "AGENTS.md",
    "GEMINI.md",
    "CONVENTIONS.md",
    ".claude/CLAUDE.md",
    ".github/copilot-instructions.md",
    ".cursorrules",
)
FOLDER_PATTERNS = (
    (".claude/rules", "*.md", "rule"),
    (".github/instructions", "*.md", "instructions"),
    (".cursor/rules", "*", "rule"),
    (".claude/commands", "*.md", "command"),
    (".claude/agents", "*.md", "agent"),
    (".claude/skills", "*/SKILL.md", "skill"),
)
GLOBAL_SLUG = "(global)"


def single_files(directory):
    found = []
    for name in INSTRUCTION_FILES:
        path = directory / name
        if path.is_file():
            found.append(file_record(path, "instructions", name))
    return found


def folder_files(directory):
    found = []
    for folder, pattern, kind in FOLDER_PATTERNS:
        for path in sorted((directory / folder).glob(pattern)):
            if path.is_file():
                found.append(file_record(path, kind, str(path.relative_to(directory))))
    return found


def unique_files(records):
    seen = set()
    unique = []
    for record in records:
        resolved = Path(record["path"]).resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(record)
    return unique


def project_files(directory):
    return unique_files(single_files(directory) + folder_files(directory))


def global_files(layout):
    records = []
    for root in account_roots(layout).values():
        path = root / "CLAUDE.md"
        if path.is_file():
            records.append(file_record(path, "instructions", str(path)))
    return unique_files(records)


def project_servers(layout, directory):
    found = []
    for account, root in account_roots(layout).items():
        configuration = read_json(root / ".claude.json")
        for name in configuration.get("projects", {}).get(str(directory), {}).get("mcpServers", {}):
            found.append({"name": name, "account": account})
    return found


def project_slugs(layout):
    slugs = set(layout.bank_slugs())
    for account in layout.account_names():
        projects = layout.account_dir(account) / "projects"
        slugs.update(path.name for path in projects.iterdir() if path.is_dir())
    return sorted(slugs)


def count_notes(notes):
    counts = {}
    for note in notes:
        counts[note["slug"]] = counts.get(note["slug"], 0) + 1
    return counts


SLUG_PREFIXES = ("-home-", "-mnt-data-", "-mnt-", "-tmp-")


def home_alias(directory):
    """Show a path through a symlink in the home folder, like ~/workspace/personal, when there is one."""
    for link in sorted((Path.home() / "workspace").glob("*")):
        if link.is_symlink() and directory.is_relative_to(link.resolve()):
            return link / directory.relative_to(link.resolve())
    return directory


def display_path(directory):
    try:
        relative = home_alias(directory).relative_to(Path.home())
    except ValueError:
        return str(directory)
    return "~" if str(relative) == "." else f"~/{relative}"


def slug_title(slug):
    """Best effort for a folder that is gone: drop the home folder and common parent folders from the slug."""
    home_slug = sanitize(str(Path.home()))
    if slug == home_slug:
        return "Home folder"
    for prefix in (f"{home_slug}-workspace-", f"{home_slug}-projects-", f"{home_slug}-", *SLUG_PREFIXES):
        if slug.startswith(prefix):
            return slug[len(prefix) :]
    return slug


def display_name(slug, directory):
    if directory is None:
        return slug_title(slug)
    if directory == Path.home():
        return "Home folder"
    return directory.name


def display_subtitle(slug, directory):
    return display_path(directory) if directory else f"folder gone ({slug})"


def build_project(layout, slug, directory, note_count):
    files = project_files(directory) if directory else []
    servers = project_servers(layout, directory) if directory else []
    return {
        "slugs": [slug],
        "name": display_name(slug, directory),
        "subtitle": display_subtitle(slug, directory),
        "path": str(directory) if directory else "",
        "exists": directory is not None,
        "note_count": note_count,
        "files": files,
        "servers": servers,
    }


def generic_project(layout, note_count):
    """The notes that belong to no project folder."""
    return {
        "slugs": [GENERIC_SLUG],
        "name": "Generic",
        "subtitle": "notes for every project",
        "path": "",
        "exists": True,
        "note_count": note_count,
        "files": [],
        "servers": [],
        "accounts": layout.account_names(),
    }


def prefer_home_name(first, second):
    return first if first["subtitle"].startswith("~") or not second["subtitle"].startswith("~") else second


def merge_projects(first, second):
    """Two slugs can name one folder, for example through a symlink."""
    winner = prefer_home_name(first, second)
    return {
        **winner,
        "slugs": first["slugs"] + second["slugs"],
        "note_count": first["note_count"] + second["note_count"],
        "files": unique_files(first["files"] + second["files"]),
        "servers": first["servers"] + [item for item in second["servers"] if item not in first["servers"]],
    }


def group_projects(projects):
    grouped = {}
    for project in projects:
        key = str(Path(project["path"]).resolve()) if project["path"] else project["slugs"][0]
        grouped[key] = merge_projects(grouped[key], project) if key in grouped else project
    return list(grouped.values())


def disambiguate(projects):
    """Two folders with the same name get their parent folder in front, so the list stays readable."""
    counts = {}
    for project in projects:
        if project["path"]:
            counts[project["name"]] = counts.get(project["name"], 0) + 1
    for project in projects:
        if counts.get(project["name"], 0) > 1 and project["path"]:
            parent = Path(project["path"]).parent.name
            project["name"] = f"{parent}/{project['name']}"
    return projects


def slug_labels(projects):
    labels = {}
    for project in projects:
        for slug in project["slugs"]:
            labels[slug] = {"title": project["name"], "subtitle": project["subtitle"]}
    return labels


def with_accounts(layout, project, rules):
    return {**project, "accounts": ownership.project_accounts(layout, project, rules)}


def scan_projects(layout):
    notes = catalog.list_notes(layout)
    counts = count_notes(notes)
    projects = []
    for slug in project_slugs(layout):
        if slug == GENERIC_SLUG:
            continue
        project = build_project(layout, slug, slug_directory(slug), counts.get(slug, 0))
        if project["note_count"] or project["files"] or project["servers"]:
            projects.append(project)
    glob = {
        "slugs": [GLOBAL_SLUG],
        "name": "Global",
        "subtitle": "instructions for every project",
        "path": "",
        "exists": True,
        "note_count": 0,
        "files": global_files(layout),
        "servers": [],
        "accounts": layout.account_names(),
    }
    rules = ownership.load_rules(ownership.rules_file_path(layout))
    grouped = [with_accounts(layout, project, rules) for project in group_projects(projects)]
    ordered = sorted(disambiguate(grouped), key=lambda project: project["name"].lower())
    generic = [generic_project(layout, counts[GENERIC_SLUG])] if counts.get(GENERIC_SLUG) else []
    return {"projects": [glob, *generic, *ordered], "notes": notes}


def known_files(layout, scan, inventory):
    known = {record["path"]: record["kind"] for project in scan["projects"] for record in project["files"]}
    known.update(inventory_paths(inventory))
    return known

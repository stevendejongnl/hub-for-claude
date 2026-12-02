"""List the skills, plugins, MCP servers, hooks, commands and agents each account uses.

Everything here is read-only. Secrets in the configuration are hidden before they leave this module.
"""

import hashlib
import json
from pathlib import Path

from claude_hub.files import file_record
from claude_hub.notes import parse_text, read_text
from claude_hub.redact import redact_arguments, redact_command, redact_url

CATEGORIES = ("skills", "plugins", "mcp_servers", "hooks", "commands", "agents")


def read_json(path):
    try:
        loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def merge_accounts(records, key_function):
    merged = {}
    for record in records:
        key = key_function(record)
        if key not in merged:
            merged[key] = {**record, "accounts": []}
        merged[key]["accounts"].append(record["account"])
    for record in merged.values():
        record["accounts"] = sorted(set(record["accounts"]))
        record.pop("account")
    return sorted(merged.values(), key=lambda record: record["name"].lower())


def account_roots(layout):
    roots = dict(layout.account_dirs())
    roots.setdefault("default", layout.claude_root)
    roots["shared"] = layout.claude_root / "shared"
    return roots


def front_matter_of(path):
    return parse_text(read_text(path)).front_matter


def markdown_files(directory):
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.glob("*.md") if path.is_file())


def markdown_records(roots, folder, kind):
    records = []
    for account, root in roots.items():
        for path in markdown_files(root / folder):
            records.append({**file_record(path, kind, path.stem), "name": path.stem, "account": account})
    return records


def skill_records(roots):
    records = []
    for account, root in roots.items():
        for entry in sorted((root / "skills").glob("*/SKILL.md")):
            front_matter = front_matter_of(entry)
            name = str(front_matter.get("name", entry.parent.name))
            description = " ".join(str(front_matter.get("description", "")).split())
            record = file_record(entry, "skill", entry.parent.name)
            records.append({**record, "name": name, "description": description, "account": account})
    return merge_accounts(records, lambda record: Path(record["path"]).resolve())


def plugin_contents(install_path):
    root = Path(install_path)
    counts = {folder: len(list((root / folder).glob("*"))) for folder in ("skills", "commands", "agents")}
    counts["mcp"] = int((root / ".mcp.json").is_file())
    return counts


def plugin_description(install_path):
    manifest = read_json(Path(install_path) / ".claude-plugin" / "plugin.json")
    return " ".join(str(manifest.get("description", "")).split())


def plugin_records(roots):
    records = []
    for account, root in roots.items():
        installed = read_json(root / "plugins" / "installed_plugins.json").get("plugins", {})
        enabled = read_json(root / "settings.json").get("enabledPlugins", {})
        for identifier, installs in installed.items():
            name, _, marketplace = identifier.partition("@")
            first = installs[0] if installs else {}
            records.append({
                "account": account,
                "name": name,
                "marketplace": marketplace,
                "version": str(first.get("version", "")),
                "scopes": sorted({item.get("scope", "") for item in installs}),
                "enabled": bool(enabled.get(identifier)),
                "description": plugin_description(first["installPath"]) if first.get("installPath") else "",
                "contents": plugin_contents(first["installPath"]) if first.get("installPath") else {},
            })
    return merge_accounts(records, lambda record: (record["name"], record["marketplace"], record["enabled"]))


def server_summary(name, definition):
    summary = {"name": name, "transport": str(definition.get("type", "stdio"))}
    if definition.get("url"):
        summary["target"] = redact_url(definition["url"])
    else:
        command = " ".join([str(definition.get("command", ""))] + redact_arguments(definition.get("args", [])))
        summary["target"] = command.strip()
    summary["secret_names"] = sorted(list(definition.get("env", {})) + list(definition.get("headers", {})))
    return summary


def server_records(roots):
    records = []
    for account, root in roots.items():
        configuration = read_json(root / ".claude.json")
        for name, definition in configuration.get("mcpServers", {}).items():
            records.append({**server_summary(name, definition), "account": account, "scope": "user", "project": ""})
        for project, settings in configuration.get("projects", {}).items():
            for name, definition in settings.get("mcpServers", {}).items():
                summary = server_summary(name, definition)
                records.append({**summary, "account": account, "scope": "project", "project": project})
    return merge_accounts(
        records, lambda record: (record["name"], record["scope"], record["project"], record["target"])
    )


def hook_records(roots):
    records = []
    for account, root in roots.items():
        for event, groups in read_json(root / "settings.json").get("hooks", {}).items():
            for group in groups:
                for hook in group.get("hooks", []):
                    command = redact_command(hook.get("command", hook.get("type", "")))
                    matcher = group.get("matcher", "")
                    records.append({"account": account, "name": event, "matcher": matcher, "command": command})
    return merge_accounts(records, lambda record: (record["name"], record["matcher"], record["command"]))


IDENTITY_FIELDS = {
    "skills": ("path",),
    "plugins": ("name", "marketplace", "enabled"),
    "mcp_servers": ("name", "scope", "project", "target"),
    "hooks": ("name", "matcher", "command"),
    "commands": ("path",),
    "agents": ("path",),
}


def identify(category, record):
    values = json.dumps([category, *(record[field] for field in IDENTITY_FIELDS[category])])
    return hashlib.sha256(values.encode("utf-8")).hexdigest()[:16]


def build_inventory(layout):
    roots = account_roots(layout)
    found = {
        "skills": skill_records(roots),
        "plugins": plugin_records(roots),
        "mcp_servers": server_records(roots),
        "hooks": hook_records(roots),
        "commands": merge_accounts(markdown_records(roots, "commands", "command"), lambda record: record["path"]),
        "agents": merge_accounts(markdown_records(roots, "agents", "agent"), lambda record: record["path"]),
    }
    for category, records in found.items():
        for record in records:
            record["id"] = identify(category, record)
    return found


def inventory_paths(inventory):
    categories = ("skills", "commands", "agents")
    return {record["path"]: record["kind"] for category in categories for record in inventory[category]}

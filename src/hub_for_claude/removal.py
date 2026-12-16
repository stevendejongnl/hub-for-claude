"""Delete or unregister one entry of the Tools view.

Files go to the trash folder. Before a configuration is changed, what is taken out is saved there too.
"""

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from hub_for_claude import inventory
from hub_for_claude.redact import redact_command

PLUGIN_TIMEOUT_SECONDS = 60


def trash_folder(trash_root, category):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder = Path(trash_root) / stamp / "tools" / category
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save_private(path, text):
    """Saved configuration can hold secrets, so only the user may read it."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)


def replace_json(path, data):
    """Write through a temporary file, so a reader never sees half a file. Links and permissions stay."""
    target = Path(path).resolve()
    temporary = target.with_name(f"{target.name}.hub-for-claude-new")
    save_private(temporary, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    shutil.copymode(target, temporary)
    os.replace(temporary, target)


def configurations(layout, record, filename):
    """The configuration files behind a record, each one only once."""
    roots = inventory.account_roots(layout)
    paths = [roots[account] / filename for account in record["accounts"] if account in roots]
    return list({path.resolve(): path for path in paths if path.is_file()}.values())


def move_to_trash(trash_root, category, source):
    folder = trash_folder(trash_root, category)
    (folder / "origin.txt").write_text(f"{source}\n", encoding="utf-8")
    destination = folder / source.name
    shutil.move(str(source), str(destination))
    return destination


def remove_skill(layout, trash_root, record):
    return move_to_trash(trash_root, "skills", Path(record["path"]).parent)


def remove_markdown(layout, trash_root, record):
    return move_to_trash(trash_root, f"{record['kind']}s", Path(record["path"]))


def take_server(configuration, record):
    holder = configuration
    if record["scope"] == "project":
        holder = configuration.get("projects", {}).get(record["project"], {})
    return holder.get("mcpServers", {}).pop(record["name"], None)


def remove_server(layout, trash_root, record):
    if record["scope"] == "plugin":
        raise ValueError(f"this server comes with the {record['plugin']} plugin: uninstall the plugin instead")
    folder = trash_folder(trash_root, "mcp_servers")
    for number, path in enumerate(configurations(layout, record, ".claude.json")):
        configuration = inventory.read_json(path)
        definition = take_server(configuration, record)
        if definition is None:
            continue
        saved = {"file": str(path), "project": record["project"], "name": record["name"], "definition": definition}
        save_private(folder / f"{number}.json", json.dumps(saved, indent=2))
        replace_json(path, configuration)
    return folder


def matches_hook(record, group, hook):
    command = redact_command(hook.get("command", hook.get("type", "")))
    return group.get("matcher", "") == record["matcher"] and command == record["command"]


def without_hook(groups, record):
    kept = []
    for group in groups:
        hooks = [hook for hook in group.get("hooks", []) if not matches_hook(record, group, hook)]
        if hooks:
            kept.append({**group, "hooks": hooks})
    return kept


def remove_hook(layout, trash_root, record):
    folder = trash_folder(trash_root, "hooks")
    for number, path in enumerate(configurations(layout, record, "settings.json")):
        settings = inventory.read_json(path)
        events = settings.get("hooks", {})
        if record["name"] not in events:
            continue
        save_private(folder / f"{number}-settings.json", path.read_text(encoding="utf-8"))
        (folder / f"{number}-origin.txt").write_text(f"{path}\n", encoding="utf-8")
        events[record["name"]] = without_hook(events[record["name"]], record)
        if not events[record["name"]]:
            del events[record["name"]]
        replace_json(path, settings)
    return folder


def plugin_environment(layout, account, root):
    environment = dict(os.environ)
    environment.pop("CLAUDE_CONFIG_DIR", None)
    if root != layout.claude_root or account != "default":
        environment["CLAUDE_CONFIG_DIR"] = str(root)
    return environment


def run_claude(layout, account, root, arguments):
    command = [shutil.which("claude") or "claude", *arguments]
    try:
        result = subprocess.run(
            command,
            env=plugin_environment(layout, account, root),
            capture_output=True,
            text=True,
            check=False,
            timeout=PLUGIN_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.SubprocessError as problem:
        raise ValueError(f"claude did not answer for {account}") from problem
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()
        raise ValueError(f"claude could not do this for {account}: {message}")


def run_for_accounts(layout, record, arguments, run):
    roots = inventory.account_roots(layout)
    for account in record["accounts"]:
        run(layout, account, roots[account], arguments)


def remove_plugin(layout, record, run):
    if "user" not in record["scopes"]:
        raise ValueError("this plugin is installed for a project: uninstall it from that project with /plugin")
    identifier = f"{record['name']}@{record['marketplace']}"
    run_for_accounts(layout, record, ["plugin", "uninstall", identifier, "--scope", "user"], run)


def remove_marketplace(layout, record, run):
    run_for_accounts(layout, record, ["plugin", "marketplace", "remove", record["name"]], run)


# These move files to the trash.
FILE_REMOVERS = {
    "skills": remove_skill,
    "commands": remove_markdown,
    "agents": remove_markdown,
    "mcp_servers": remove_server,
    "hooks": remove_hook,
}
# These ask the claude command to do it.
CLAUDE_REMOVERS = {"plugins": remove_plugin, "marketplaces": remove_marketplace}


def find_record(layout, category, identifier):
    """The entry is looked up again here, so a request can only name something that is really listed."""
    for record in inventory.build_inventory(layout)[category]:
        if record["id"] == identifier:
            return record
    raise ValueError("this entry is no longer there; reload the page")


def remove(layout, trash_root, category, identifier, run=run_claude):
    if category in FILE_REMOVERS:
        return FILE_REMOVERS[category](layout, trash_root, find_record(layout, category, identifier))
    if category in CLAUDE_REMOVERS:
        return CLAUDE_REMOVERS[category](layout, find_record(layout, category, identifier), run)
    raise ValueError("unknown category")

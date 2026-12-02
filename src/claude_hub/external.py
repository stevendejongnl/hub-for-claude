"""Open a note or instruction file in the user's own editor: a terminal editor such as vim, or a GUI editor.

The commands come from this module and from the user's config file, never from a request.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

PLACEHOLDER = "{file}"
TERMINAL_EDITOR_FALLBACKS = ("nvim", "vim", "vi", "nano")
TERMINALS = (
    ("x-terminal-emulator", ["-e"]),
    ("kitty", []),
    ("alacritty", ["-e"]),
    ("foot", []),
    ("wezterm", ["start", "--"]),
    ("gnome-terminal", ["--"]),
    ("konsole", ["-e"]),
    ("xfce4-terminal", ["-x"]),
    ("xterm", ["-e"]),
)
GUI_EDITORS = (
    ("code", "VS Code", "code"),
    ("codium", "VSCodium", "codium"),
    ("cursor", "Cursor", "cursor"),
    ("zed", "Zed", "zed"),
    ("subl", "Sublime Text", "subl"),
    ("gedit", "gedit", "gedit"),
    ("kate", "Kate", "kate"),
)


def config_file_path():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_home / "claude-hub" / "editors.json"


def custom_editors():
    """Editors from editors.json: a list of {"name": ..., "command": ["tool", "{file}"]}."""
    try:
        loaded = json.loads(config_file_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = []
    for index, item in enumerate(loaded if isinstance(loaded, list) else []):
        command = item.get("command") if isinstance(item, dict) else None
        if not isinstance(command, list) or not all(isinstance(part, str) for part in command):
            continue
        if PLACEHOLDER not in command:
            continue
        label = str(item.get("name", command[0]))
        entry = {"id": f"custom:{index}", "label": label, "command": command}
        found.append({**entry, "default": item.get("default") is True})
    return sorted(found, key=lambda entry: not entry["default"])


def terminal_editor_words():
    configured = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if configured:
        return shlex.split(configured)
    found = [name for name in TERMINAL_EDITOR_FALLBACKS if shutil.which(name)]
    return [found[0]] if found else []


def terminal_prefix():
    """The command that starts a terminal and runs what follows it, or None when no terminal is found."""
    wanted = os.environ.get("TERMINAL")
    if wanted and shutil.which(wanted):
        known = dict(TERMINALS)
        return [wanted, *known.get(Path(wanted).name, ["-e"])]
    for name, arguments in TERMINALS:
        if shutil.which(name):
            return [name, *arguments]
    return None


def mac_terminal_command(words, path):
    script = " ".join(shlex.quote(word) for word in [*words, str(path)])
    run = f'tell application "Terminal" to do script {json.dumps(script)}'
    return ["osascript", "-e", run, "-e", 'tell application "Terminal" to activate']


def terminal_command(path):
    words = terminal_editor_words()
    if not words:
        return None
    if sys.platform == "darwin":
        return mac_terminal_command(words, path)
    prefix = terminal_prefix()
    return [*prefix, *words, str(path)] if prefix else None


def default_app_command(path):
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    return [opener, str(path)] if shutil.which(opener) else None


def fill(command, path):
    return [part.replace(PLACEHOLDER, str(path)) for part in command]


def custom_builder(item):
    command = item["command"]
    return {"id": item["id"], "label": item["label"], "build": lambda path: fill(command, path)}


def builders():
    """Every editor this machine offers: id, label and a function from file path to command."""
    found = []
    for item in custom_editors():
        if item["default"]:
            found.append(custom_builder(item))
    if terminal_command(Path("x")):
        label = "Terminal editor (" + " ".join(terminal_editor_words()) + ")"
        found.append({"id": "terminal", "label": label, "build": terminal_command})
    for editor_id, label, program in GUI_EDITORS:
        if shutil.which(program):
            found.append({"id": editor_id, "label": label, "build": lambda path, program=program: [program, str(path)]})
    for item in custom_editors():
        if not item["default"]:
            found.append(custom_builder(item))
    if default_app_command(Path("x")):
        found.append({"id": "default", "label": "Default app", "build": default_app_command})
    return found


def list_editors():
    return [{"id": item["id"], "label": item["label"]} for item in builders()]


def open_in_editor(editor_id, path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("file not found")
    for item in builders():
        if item["id"] == editor_id:
            command = item["build"](path)
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return item["label"]
    raise ValueError(f"unknown editor: {editor_id}")

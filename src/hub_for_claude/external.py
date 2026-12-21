"""Open a note or instruction file in the user's own editor: a terminal editor such as vim, or a GUI editor.

The commands come from this module and from the user's config file, never from a request.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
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


def launch_detached(command):
    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def is_executable(path):
    return os.access(path, os.X_OK)


@dataclass
class Desktop:
    """What this module needs from the computer it runs on. Tests pass their own."""

    variables: Mapping = field(default_factory=lambda: os.environ)
    platform: str = sys.platform
    which: Callable = shutil.which
    executable: Callable = is_executable
    launch: Callable = launch_detached
    open_page: Callable = webbrowser.open


def custom_editors(config_directory):
    """Editors from editors.json: a list of {"name": ..., "command": ["tool", "{file}"]}."""
    try:
        loaded = json.loads((config_directory / "editors.json").read_text(encoding="utf-8"))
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


def terminal_editor_words(desktop):
    configured = desktop.variables.get("VISUAL") or desktop.variables.get("EDITOR")
    if configured:
        return shlex.split(configured)
    found = [name for name in TERMINAL_EDITOR_FALLBACKS if desktop.which(name)]
    return [found[0]] if found else []


def terminal_prefix(desktop):
    """The command that starts a terminal and runs what follows it, or None when no terminal is found."""
    wanted = desktop.variables.get("TERMINAL")
    if wanted and desktop.which(wanted):
        known = dict(TERMINALS)
        return [wanted, *known.get(Path(wanted).name, ["-e"])]
    for name, arguments in TERMINALS:
        if desktop.which(name):
            return [name, *arguments]
    return None


def mac_terminal_command(words, path):
    script = " ".join(shlex.quote(word) for word in [*words, str(path)])
    run = f'tell application "Terminal" to do script {json.dumps(script)}'
    return ["osascript", "-e", run, "-e", 'tell application "Terminal" to activate']


def terminal_command(path, desktop):
    words = terminal_editor_words(desktop)
    if not words:
        return None
    if desktop.platform == "darwin":
        return mac_terminal_command(words, path)
    prefix = terminal_prefix(desktop)
    return [*prefix, *words, str(path)] if prefix else None


def default_app_command(path, desktop):
    opener = "open" if desktop.platform == "darwin" else "xdg-open"
    return [opener, str(path)] if desktop.which(opener) else None


def fill(command, path):
    return [part.replace(PLACEHOLDER, str(path)) for part in command]


def custom_builder(item):
    command = item["command"]
    return {"id": item["id"], "label": item["label"], "build": lambda path: fill(command, path)}


def terminal_builder(desktop):
    label = "Terminal editor (" + " ".join(terminal_editor_words(desktop)) + ")"
    return {"id": "terminal", "label": label, "build": lambda path: terminal_command(path, desktop)}


def gui_builder(editor_id, label, program):
    return {"id": editor_id, "label": label, "build": lambda path: [program, str(path)]}


def default_builder(desktop):
    return {"id": "default", "label": "Default app", "build": lambda path: default_app_command(path, desktop)}


def builders(config_directory, desktop):
    """Every editor this machine offers: id, label and a function from file path to command."""
    custom = custom_editors(config_directory)
    found = [custom_builder(item) for item in custom if item["default"]]
    if terminal_command(Path("x"), desktop):
        found.append(terminal_builder(desktop))
    found += [gui_builder(*editor) for editor in GUI_EDITORS if desktop.which(editor[2])]
    found += [custom_builder(item) for item in custom if not item["default"]]
    if default_app_command(Path("x"), desktop):
        found.append(default_builder(desktop))
    return found


def list_editors(config_directory, desktop):
    return [{"id": item["id"], "label": item["label"]} for item in builders(config_directory, desktop)]


def open_in_editor(editor_id, path, config_directory, desktop):
    path = Path(path)
    if not path.is_file():
        raise ValueError("file not found")
    for item in builders(config_directory, desktop):
        if item["id"] == editor_id:
            desktop.launch(item["build"](path))
            return item["label"]
    raise ValueError(f"unknown editor: {editor_id}")


def open_folder(folder, desktop):
    command = default_app_command(Path(folder), desktop)
    if command is None or not Path(folder).is_dir():
        raise ValueError("no default app found to open a folder")
    desktop.launch(command)
    return "Default app"

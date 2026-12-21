"""A backend you describe yourself, for any terminal program. Settings are in terminals.json:

    {"name": "WezTerm", "launch": ["wezterm", "cli", "spawn", "--cwd", "{directory}", "--", "{command}"],
     "focus": ["wezterm", "cli", "activate-pane", "--pane-id", "{pid}"], "send": ["my-sender", "{text}"]}

Each word is a template. {directory}, {command}, {pid} and {text} are filled in. {command} is one word with the
whole command line, quoted for a shell."""

import json
import shlex

from hub_for_claude.workflows.session_terminal import run_command

KINDS = ("launch", "focus", "send")


def load_custom(config_directory):
    try:
        loaded = json.loads((config_directory / "terminals.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) and is_template(loaded) else None


def is_template(settings):
    for kind in KINDS:
        template = settings.get(kind)
        if template is not None and not (
            isinstance(template, list) and all(isinstance(word, str) for word in template)
        ):
            return False
    return any(settings.get(kind) for kind in KINDS)


def fill(template, values):
    return [word.format_map(values) for word in template]


class Custom:
    headless = False

    def __init__(self, settings, run=run_command):
        self.settings = settings
        self.run = run
        self.name = "custom"
        self.label = str(settings.get("name", "Custom"))

    def available(self):
        return True

    def execute(self, kind, **values):
        template = self.settings.get(kind)
        if not template:
            return False
        try:
            code, _ = self.run(fill(template, {"directory": "", "command": "", "pid": "", "text": "", **values}))
        except (KeyError, IndexError, ValueError):
            return False
        return code == 0

    def find(self, pid):
        return str(pid) if self.settings.get("focus") else None

    def focus(self, handle):
        return self.execute("focus", pid=handle)

    def launch(self, command, directory):
        return self.execute("launch", command=shlex.join(command), directory=str(directory))

    def send(self, handle, text):
        return self.execute("send", pid=handle, text=text)

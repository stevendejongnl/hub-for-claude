"""The Herdr backend. Written from the Herdr documentation: check it on a live install before you rely on it.

Herdr has no command that starts a pane with a command in one step, so this backend cannot start sessions yet."""

from hub_for_claude.workflows.session_terminal import run_command
from hub_for_claude.workflows.terminal_environment import inherited_values, read_environment


class Herdr:
    name = "herdr"
    label = "Herdr"
    headless = False

    def __init__(self, run=run_command, environment_of=read_environment):
        self.run = run
        self.environment_of = environment_of

    def available(self):
        code, text = self.run(["herdr", "workspace", "list"])
        return code == 0 and bool(text.strip())

    def find(self, pid):
        if not self.available():
            return None
        found = inherited_values(pid, ("HERDR_PANE_ID",), self.run, self.environment_of)
        return found["HERDR_PANE_ID"] if found else None

    def focus(self, pane):
        code, _ = self.run(["herdr", "agent", "focus", pane])
        return code == 0

    def launch(self, command, directory):
        return False

    def send(self, pane, text):
        typed, _ = self.run(["herdr", "pane", "send-text", pane, text])
        submitted, _ = self.run(["herdr", "pane", "send-keys", pane, "enter"])
        return typed == 0 and submitted == 0

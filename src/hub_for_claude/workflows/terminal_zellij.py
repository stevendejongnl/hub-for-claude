"""The Zellij backend. Written from the Zellij documentation: check it on a live install before you rely on it."""

from hub_for_claude.workflows.session_terminal import run_command
from hub_for_claude.workflows.terminal_environment import inherited_values, read_environment


def session_arguments(session):
    return ["zellij", "--session", session, "action"]


class Zellij:
    name = "zellij"
    label = "Zellij"
    headless = False

    def __init__(self, run=run_command, environment_of=read_environment):
        self.run = run
        self.environment_of = environment_of

    def sessions(self):
        code, text = self.run(["zellij", "list-sessions", "--short", "--no-formatting"])
        return [line.strip() for line in text.splitlines() if line.strip()] if code == 0 else []

    def available(self):
        return bool(self.sessions())

    def find(self, pid):
        """`(session, pane)` from the variables that Zellij sets in every pane it starts."""
        if not self.available():
            return None
        names = ("ZELLIJ_SESSION_NAME", "ZELLIJ_PANE_ID")
        found = inherited_values(pid, names, self.run, self.environment_of)
        return (found[names[0]], found[names[1]]) if found else None

    def focus(self, handle):
        session, pane = handle
        code, _ = self.run([*session_arguments(session), "focus-pane-id", pane])
        return code == 0

    def launch(self, command, directory):
        sessions = self.sessions()
        if not sessions:
            return False
        code, _ = self.run([*session_arguments(sessions[0]), "new-pane", "--cwd", str(directory), "--", *command])
        return code == 0

    def send(self, handle, text):
        session, pane = handle
        typed, _ = self.run([*session_arguments(session), "write-chars", "--pane-id", pane, text])
        submitted, _ = self.run([*session_arguments(session), "write", "--pane-id", pane, "13"])
        return typed == 0 and submitted == 0

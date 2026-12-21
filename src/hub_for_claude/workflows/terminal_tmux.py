"""The tmux backend."""

import shlex

from hub_for_claude.workflows.session_terminal import find_pane, jump_to_pane, run_command


class Tmux:
    name = "tmux"
    label = "tmux"
    headless = False

    def __init__(self, run=run_command):
        self.run = run

    def available(self):
        code, _ = self.run(["tmux", "list-sessions"])
        return code == 0

    def find(self, pid):
        return find_pane(pid, self.run)

    def focus(self, pane):
        self.run(["tmux", "select-window", "-t", pane])
        self.run(["tmux", "select-pane", "-t", pane])
        return True

    def launch(self, command, directory):
        code, _ = self.run(["tmux", "new-window", "-c", str(directory), shlex.join(command)])
        return code == 0

    def send(self, pane, text):
        typed, _ = self.run(["tmux", "send-keys", "-t", pane, "-l", text])
        submitted, _ = self.run(["tmux", "send-keys", "-t", pane, "Enter"])
        return typed == 0 and submitted == 0

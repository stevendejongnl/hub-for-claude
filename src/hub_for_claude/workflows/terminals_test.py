from pathlib import Path

from hub_for_claude.workflows.session_terminal_test import Machine
from hub_for_claude.workflows.terminal_background import Background
from hub_for_claude.workflows.terminal_custom import Custom, load_custom
from hub_for_claude.workflows.terminal_herdr import Herdr
from hub_for_claude.workflows.terminal_tmux import Tmux
from hub_for_claude.workflows.terminal_zellij import Zellij
from hub_for_claude.workflows.terminals import build_backends, choose, describe, locate, session_command


class Computer(Machine):
    """A stand-in computer that also answers for Zellij and Herdr, and has an environment per process."""

    def __init__(self, parents, panes=None, zellij="", herdr="", environments=None):
        super().__init__(parents, panes or {})
        self.zellij, self.herdr, self.environments = zellij, herdr, environments or {}

    def run(self, command):
        if command[0] == "zellij" and command[1] == "list-sessions":
            self.ran.append(command)
            return (0, self.zellij) if self.zellij else (1, "")
        if command[:3] == ["herdr", "workspace", "list"]:
            self.ran.append(command)
            return (0, self.herdr) if self.herdr else (127, "")
        return super().run(command)

    def environment_of(self, pid):
        return self.environments.get(pid, {})


def test_a_session_in_tmux_is_found_with_its_pane():
    computer = Computer({500: 300}, {300: "%4"})
    backend, handle = locate(500, [Tmux(computer.run), Zellij(computer.run, computer.environment_of)])
    assert (backend.name, handle) == ("tmux", "%4")


def test_a_session_in_zellij_is_found_through_the_variables_of_its_parents():
    environment = {"ZELLIJ_SESSION_NAME": "main", "ZELLIJ_PANE_ID": "3"}
    computer = Computer({500: 400, 400: 1}, zellij="main\n", environments={400: environment})
    backend, handle = locate(500, [Tmux(computer.run), Zellij(computer.run, computer.environment_of)])
    assert (backend.name, handle) == ("zellij", ("main", "3"))


def test_zellij_variables_are_ignored_when_zellij_is_not_running():
    environment = {"ZELLIJ_SESSION_NAME": "main", "ZELLIJ_PANE_ID": "3"}
    computer = Computer({500: 400, 400: 1}, zellij="", environments={400: environment})
    assert Zellij(computer.run, computer.environment_of).find(500) is None


def test_a_session_in_herdr_is_found_through_its_pane_variable():
    computer = Computer({500: 400, 400: 1}, herdr="w1\n", environments={400: {"HERDR_PANE_ID": "w1:p2"}})
    assert Herdr(computer.run, computer.environment_of).find(500) == "w1:p2"


def test_a_session_outside_every_terminal_is_not_found():
    computer = Computer({500: 1})
    backends = build_backends(Path("/nonexistent"), Path("/nonexistent"), computer.run, computer.environment_of)
    assert locate(500, backends) == (None, None)


def test_tmux_sends_text_and_then_enter():
    computer = Computer({})
    assert Tmux(computer.run).send("%4", "fix it") is True
    assert ["tmux", "send-keys", "-t", "%4", "-l", "fix it"] in computer.ran
    assert ["tmux", "send-keys", "-t", "%4", "Enter"] in computer.ran


def test_tmux_starts_a_session_in_a_new_window_of_the_directory():
    computer = Computer({})
    assert Tmux(computer.run).launch(["claude", "a b"], Path("/work")) is True
    assert ["tmux", "new-window", "-c", "/work", "claude 'a b'"] in computer.ran


def test_zellij_focuses_and_starts_through_the_named_session():
    computer = Computer({}, zellij="main\nother\n")
    backend = Zellij(computer.run, computer.environment_of)
    assert backend.focus(("main", "3")) is True
    assert backend.launch(["claude"], Path("/work")) is True
    assert ["zellij", "--session", "main", "action", "focus-pane-id", "3"] in computer.ran
    assert ["zellij", "--session", "main", "action", "new-pane", "--cwd", "/work", "--", "claude"] in computer.ran


def test_herdr_focuses_and_sends_but_cannot_start_a_session():
    computer = Computer({}, herdr="w1\n")
    backend = Herdr(computer.run, computer.environment_of)
    assert backend.focus("w1:p2") is True
    assert backend.send("w1:p2", "go") is True
    assert backend.launch(["claude"], Path("/work")) is False
    assert ["herdr", "pane", "send-keys", "w1:p2", "enter"] in computer.ran


def test_the_background_backend_starts_a_log_file_session_and_finds_nothing():
    started = []
    backend = Background(Path("/logs"), lambda *arguments: started.append(arguments) or True, lambda: 1234.9)
    assert backend.launch(["claude", "-p", "x"], Path("/work")) is True
    assert started == [(["claude", "-p", "x"], Path("/work"), Path("/logs/session-1234.log"))]
    assert backend.find(500) is None and backend.send("x", "y") is False


def test_a_custom_backend_fills_in_its_templates(tmp_path):
    settings = {"name": "Mine", "launch": ["open-here", "{directory}", "{command}"], "focus": ["raise", "{pid}"]}
    (tmp_path / "terminals.json").write_text(
        '{"name": "Mine", "launch": ["open-here", "{directory}", "{command}"], "focus": ["raise", "{pid}"]}'
    )
    assert load_custom(tmp_path) == settings
    computer = Computer({})
    backend = Custom(settings, computer.run)
    assert backend.launch(["claude", "hi there"], Path("/work")) is True
    assert backend.focus(backend.find(500)) is True
    assert ["open-here", "/work", "claude 'hi there'"] in computer.ran
    assert ["raise", "500"] in computer.ran
    assert backend.send("500", "text") is False


def test_a_broken_custom_file_is_ignored(tmp_path):
    (tmp_path / "terminals.json").write_text('{"launch": "not a list"}')
    assert load_custom(tmp_path) is None
    assert load_custom(tmp_path / "missing") is None


def test_only_an_available_backend_is_chosen():
    computer = Computer({}, herdr="")
    backends = build_backends(Path("/c"), Path("/l"), computer.run, computer.environment_of)
    assert choose(backends, "herdr") is None
    assert choose(backends, "tmux").name == "tmux"
    assert {entry["name"]: entry["available"] for entry in describe(backends)}["background"] is True


def test_session_commands_pick_the_account_and_mode():
    base = ["env", "CLAUDE_CONFIG_DIR=/acc", "claude"]
    assert session_command("/acc", "", False) == base
    assert session_command("/acc", "go", False) == [*base, "go"]
    assert session_command("/acc", "go", True) == [*base, "-p", "go"]

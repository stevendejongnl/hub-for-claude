"""All terminal backends together: find where a running session lives, focus it, prompt it, start a new one."""

from hub_for_claude.workflows.session_terminal import run_command
from hub_for_claude.workflows.terminal_background import Background, start_detached
from hub_for_claude.workflows.terminal_custom import Custom, load_custom
from hub_for_claude.workflows.terminal_environment import read_environment
from hub_for_claude.workflows.terminal_herdr import Herdr
from hub_for_claude.workflows.terminal_tmux import Tmux
from hub_for_claude.workflows.terminal_zellij import Zellij


def build_backends(
    config_directory, log_directory, run=run_command, environment_of=read_environment, start=start_detached
):
    """Detection order matters: a session sits in one terminal program, and a custom backend only fills the gaps."""
    backends = [Tmux(run), Zellij(run, environment_of), Herdr(run, environment_of)]
    custom = load_custom(config_directory)
    if custom is not None:
        backends.append(Custom(custom, run))
    return [*backends, Background(log_directory, start)]


def locate(pid, backends):
    """`(backend, handle)` for the first backend that holds the session process, or `(None, None)`."""
    for backend in backends:
        handle = backend.find(pid)
        if handle is not None:
            return backend, handle
    return None, None


def describe(backends):
    return [
        {"name": backend.name, "label": backend.label, "available": backend.available(), "headless": backend.headless}
        for backend in backends
    ]


def choose(backends, name):
    for backend in backends:
        if backend.name == name and backend.available():
            return backend
    return None


def session_command(account_directory, prompt, headless):
    """The command line for a new Claude Code session of one account. A headless session needs a prompt."""
    command = ["env", f"CLAUDE_CONFIG_DIR={account_directory}", "claude"]
    if headless:
        return [*command, "-p", prompt]
    return [*command, prompt] if prompt else command

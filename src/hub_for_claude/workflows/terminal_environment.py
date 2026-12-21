"""Read the environment of a process, and the first value of a variable found in a process or its parents."""

from hub_for_claude.workflows.session_terminal import ancestors, run_command


def read_environment(pid):
    try:
        raw = open(f"/proc/{pid}/environ", "rb").read()
    except OSError:
        return {}
    pairs = (item.decode("utf-8", errors="replace").partition("=") for item in raw.split(b"\0") if item)
    return {name: value for name, _, value in pairs}


def inherited_values(pid, names, run=run_command, environment_of=read_environment):
    """`{name: value}` for the names that the nearest process (or parent) that has all of them sets, or None."""
    for process in ancestors(pid, run):
        environment = environment_of(process)
        if all(environment.get(name) for name in names):
            return {name: environment[name] for name in names}
    return None

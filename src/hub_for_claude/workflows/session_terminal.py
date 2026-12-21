"""Find the tmux pane that a running session lives in, and bring it forward. Optional: no tmux means no pane."""

import subprocess

MAXIMUM_PARENTS = 64


def run_command(command):
    try:
        done = subprocess.run(command, capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return done.returncode, done.stdout.decode("utf-8", errors="replace")


def parent_process(pid, run):
    code, text = run(["ps", "-o", "ppid=", "-p", str(pid)])
    return int(text.strip()) if code == 0 and text.strip().isdigit() else None


def pane_processes(run):
    """`{process id of the pane's shell: pane id}` for every pane of the tmux server, or {} without one."""
    code, text = run(["tmux", "list-panes", "-a", "-F", "#{pane_pid} #{pane_id}"])
    rows = [line.split() for line in text.splitlines()] if code == 0 else []
    return {int(row[0]): row[1] for row in rows if len(row) == 2 and row[0].isdigit()}


def ancestors(pid, run=run_command):
    """The process and its parents, nearest first. A loop or a very deep tree ends the walk."""
    chain = []
    while pid and pid not in chain and len(chain) < MAXIMUM_PARENTS:
        chain.append(pid)
        pid = parent_process(pid, run)
    return chain


def find_pane(pid, run=run_command):
    """The pane id (like `%4`) that holds this process, found by walking up its parent processes."""
    panes = pane_processes(run)
    seen = set()
    while panes and pid and pid not in seen and len(seen) < MAXIMUM_PARENTS:
        if pid in panes:
            return panes[pid]
        seen.add(pid)
        pid = parent_process(pid, run)
    return None


def jump_to_pane(pid, run=run_command):
    pane = find_pane(pid, run)
    if pane is None:
        return False
    run(["tmux", "select-window", "-t", pane])
    run(["tmux", "select-pane", "-t", pane])
    return True

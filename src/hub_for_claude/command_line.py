"""Command line entry point: sync, serve, open, health and mcp."""

import argparse
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from hub_for_claude import external, health, legacy, server, sync, updates
from hub_for_claude.workflows import task_board

DEFAULT_PORT = 8791
HOST = "127.0.0.1"
# The second title is a server from before the rename that still runs.
PAGE_TITLES = (b"<title>Hub for Claude</title>", b"<title>Claude Hub</title>")
IDLE_MINUTES_WHEN_OPENED = 30
TASK_TICK_SECONDS = 5
IDLE_CHECK_SECONDS = 30
STARTUP_WAIT_SECONDS = 10
CHROMIUM_COMMANDS = (
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
    "chrome",
    "brave",
    "brave-browser",
    "microsoft-edge",
    "microsoft-edge-stable",
)
CHROMIUM_MAC_APPS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)


def default_root():
    return Path(legacy.environment("ROOT") or Path.home() / ".claude")


def default_trash():
    return legacy.folder("DATA") / "trash"


def usage_cache_path():
    return legacy.folder("CACHE") / "usage.json"


def build_parser():
    parser = argparse.ArgumentParser(prog="hub-for-claude")
    parser.add_argument("--root", type=Path, default=default_root(), help="the .claude directory (default: ~/.claude)")
    parser.add_argument(
        "--account",
        action="append",
        default=[],
        metavar="NAME=DIR",
        help="a config directory that holds projects/, like work=$HOME/.claude-work; repeat per account",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    syncer = commands.add_parser("sync", help="link shared notes into every account")
    syncer.add_argument("--remote", action="store_true", help="also pull and push the memory bank")
    commands.add_parser("health", help="print problems found in the notes")
    serve = commands.add_parser("serve", help="start the local web interface")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"the port (default: {DEFAULT_PORT})")
    serve.add_argument("--no-open", action="store_true", help="do not open the browser")
    serve.add_argument("--idle-minutes", type=float, default=0, help="stop after this idle time, 0 means never")
    commands.add_parser("mcp", help="run the read-only MCP server over stdio")
    opener = commands.add_parser("open", help="start the web interface in the background if needed, then open it")
    opener.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"the port (default: {DEFAULT_PORT})")
    opener.add_argument("--tab", action="store_true", help="use a browser tab instead of an app window")
    return parser


def default_log():
    return legacy.folder("STATE") / "server.log"


def is_idle(last_request, now, limit_seconds):
    return limit_seconds > 0 and now - last_request > limit_seconds


def stop_when_idle(app, uvicorn_server, limit_seconds):
    interval = min(IDLE_CHECK_SECONDS, limit_seconds / 2)
    while not uvicorn_server.should_exit:
        time.sleep(interval)
        if is_idle(app.state.last_request, time.monotonic(), limit_seconds) and not app.state.tasks.has_work():
            uvicorn_server.should_exit = True


def page_state(port):
    """Return "ours", "foreign" or "down" for whatever listens on the port."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/", timeout=2) as response:
            page = response.read()
            return "ours" if any(title in page for title in PAGE_TITLES) else "foreign"
    except urllib.error.HTTPError:
        return "foreign"
    except OSError:
        return "down"


def start_background_server(root, port, accounts):
    log_path = default_log()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "hub_for_claude", "--root", str(root)]
    for name, directory in accounts.items():
        command += ["--account", f"{name}={directory}"]
    command += ["serve", "--no-open"]
    command += ["--port", str(port), "--idle-minutes", str(IDLE_MINUTES_WHEN_OPENED)]
    with open(log_path, "ab") as log:
        subprocess.Popen(command, stdout=log, stderr=log, start_new_session=True)


def wait_until_up(port):
    deadline = time.monotonic() + STARTUP_WAIT_SECONDS
    while time.monotonic() < deadline:
        if page_state(port) == "ours":
            return True
        time.sleep(0.3)
    return False


def find_chromium(desktop):
    for name in CHROMIUM_COMMANDS:
        found = desktop.which(name)
        if found:
            return found
    for path in CHROMIUM_MAC_APPS:
        if desktop.executable(path):
            return path
    return None


def window_profile_dir(variables):
    return legacy.folder("DATA", variables) / "window-profile"


def open_app_window(url, desktop):
    """Open url in its own chromeless window. Return False when no Chromium-based browser exists."""
    browser = find_chromium(desktop)
    if browser is None:
        return False
    command = [browser, f"--app={url}", f"--user-data-dir={window_profile_dir(desktop.variables)}"]
    command += ["--class=hub-for-claude", "--no-first-run", "--no-default-browser-check", "--window-size=1280,860"]
    desktop.launch(command)
    return True


def run_open(root, port, accounts, as_tab=False):
    state = page_state(port)
    if state == "foreign":
        print(f"Port {port} is used by another program. Use: hub-for-claude open --port <free port>")
        return 1
    if state == "down":
        start_background_server(root, port, accounts)
    if not wait_until_up(port):
        print(f"The server did not start. See {default_log()}")
        return 1
    url = f"http://{HOST}:{port}/"
    desktop = external.Desktop()
    if as_tab or not open_app_window(url, desktop):
        desktop.open_page(url)
    return 0


def parse_accounts(entries):
    accounts = {}
    for entry in entries:
        name, separator, directory = entry.partition("=")
        if not separator or not name or not directory:
            raise SystemExit(f"--account needs NAME=DIR, got: {entry}")
        accounts[name] = Path(directory).expanduser()
    return accounts


def describe_layout(layout):
    names = layout.account_names()
    if not names:
        return f"No Claude Code projects found under {layout.claude_root}. Use --root or --account NAME=DIR."
    return None


def run_sync(layout, remote=False):
    if not remote and not layout.can_share():
        print("Only one account found, so there is nothing to share. Notes stay where they are.")
        return 0
    report = sync.sync_everywhere(layout) if remote else sync.sync_all(layout)
    if remote and not report.remote:
        print("hub-for-claude: the memory bank has no remote, so nothing was sent or received")
    for message in report.warnings:
        print(f"hub-for-claude warning: {message}")
    for message in report.changes:
        print(f"hub-for-claude: {message}")
    return 0


def run_health(layout):
    found = health.run_health_checks(layout)
    for item in found:
        where = f"{item['account']}/{item['slug']}/{item['filename']}"
        print(f"{item['severity']:8} {item['kind']:18} {where}: {item['detail']}")
    return 1 if any(item["severity"] == "error" for item in found) else 0


def run_serve(layout, port, open_browser, idle_minutes):
    hosts = {f"{HOST}:{port}", f"localhost:{port}"}
    app = server.create_app(layout, default_trash(), hosts, usage_cache_path(), updates.Updater())
    app.state.usage.start()
    uvicorn_server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="warning"))
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=[f"http://{HOST}:{port}/"]).start()
    threading.Thread(target=task_board.tick_forever, args=(app.state.tasks, TASK_TICK_SECONDS), daemon=True).start()
    if idle_minutes > 0:
        watcher = threading.Thread(target=stop_when_idle, args=(app, uvicorn_server, idle_minutes * 60), daemon=True)
        watcher.start()
    uvicorn_server.run()
    return 0


def run_mcp(layout):
    from hub_for_claude import mcp_server

    mcp_server.create_server(layout, usage_cache_path()).run("stdio")
    return 0


def main(argv=None):
    legacy.move_old_folders()
    arguments = build_parser().parse_args(argv)
    layout = sync.Layout(arguments.root, parse_accounts(arguments.account))
    problem = describe_layout(layout)
    if problem and arguments.command in ("sync", "health"):
        print(problem)
        return 1
    if arguments.command == "mcp":
        return run_mcp(layout)
    if arguments.command == "sync":
        return run_sync(layout, arguments.remote)
    if arguments.command == "health":
        return run_health(layout)
    if arguments.command == "open":
        return run_open(arguments.root, arguments.port, layout.explicit_accounts, arguments.tab)
    return run_serve(layout, arguments.port, not arguments.no_open, arguments.idle_minutes)

"""SSH remotes: computers that you reach with ssh, listed on the Remotes tab.

The list comes from ssh-remotes.json in the config folder. For each entry the hub runs one `ssh` command that
prints the live session files of Claude Code (`<config directory>/sessions/<pid>.json`) and checks which process
is still alive. It only reads. Nothing is installed on the remote computer, and the hub never asks for a password:
ssh runs with BatchMode, so use a key, an agent or an ssh config entry."""

import json
import re
import shlex
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CONFIG_FILE = "ssh-remotes.json"
DEFAULT_DIRECTORIES = ["~/.claude"]
CONNECT_SECONDS = 8
TIMEOUT_SECONDS = 20
MARKER = "@@hub-session"
NAME_LIMIT = 60
MACHINE_PREFIX = "ssh:"

REMOTE_SCRIPT = f"""screen_of() {{
  walk=$1
  steps=0
  while [ "$walk" -gt 1 ] && [ "$steps" -lt 8 ]; do
    case "$(ps -o comm= -p "$walk" 2>/dev/null)" in
      SCREEN|screen)
        screen -ls 2>/dev/null | sed -n "s/^[[:space:]]*\\($walk\\.[^[:space:]]*\\).*/\\1/p" | head -n 1
        return ;;
    esac
    walk=$(ps -o ppid= -p "$walk" 2>/dev/null | tr -d ' ')
    [ -n "$walk" ] || return
    steps=$((steps + 1))
  done
}}
for directory in "$@"; do
  case "$directory" in
    "~") directory="$HOME" ;;
    "~/"*) directory="$HOME/${{directory#\\~/}}" ;;
  esac
  for file in "$directory"/sessions/*.json; do
    [ -f "$file" ] || continue
    pid=$(basename "$file" .json)
    case "$pid" in *[!0-9]*) continue ;; esac
    if kill -0 "$pid" 2>/dev/null; then alive=1; else alive=0; fi
    screen=-
    [ "$alive" = 1 ] && screen=$(screen_of "$pid")
    printf '%s %s %s %s %s\\n' '{MARKER}' "$alive" "$pid" "${{screen:--}}" "$directory"
    cat "$file"
    printf '\\n'
  done
done
"""

SEND_SCRIPT = """tmp=$(mktemp) || exit 1
cat > "$tmp"
screen -S "$1" -X readbuf "$tmp" && screen -S "$1" -X paste . && screen -S "$1" -X stuff "$(printf '\\r')"
code=$?
rm -f "$tmp"
exit $code
"""

SCREEN_NAME = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*")
PROMPT_LIMIT = 8000


class SshError(Exception):
    pass


def run_ssh(command, script, timeout):
    """Run a command with the script on its input. Returns the exit code, the output and the error text."""
    try:
        done = subprocess.run(command, input=script, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as problem:
        raise SshError("the ssh command is not installed on this computer") from problem
    except subprocess.TimeoutExpired as problem:
        raise SshError(f"no answer within {timeout} seconds") from problem
    return done.returncode, done.stdout, done.stderr


def clean_text(value, limit=NAME_LIMIT):
    return " ".join(str(value).split())[:limit]


def text_list(value, fallback):
    if value is None:
        return list(fallback)
    if isinstance(value, list) and all(isinstance(part, str) and part for part in value):
        return list(value)
    return None


def parse_entry(item, position):
    """One entry of the config file. Returns the entry, or a message that says what is wrong."""
    label = f"entry {position}"
    if not isinstance(item, dict):
        return None, f"{label} must be an object with at least a host"
    host = str(item.get("host", "")).strip()
    if not host or host.startswith("-") or any(char.isspace() for char in host):
        return None, f"{label} needs a host: an ssh destination such as user@server or a name from ~/.ssh/config"
    directories = text_list(item.get("directories"), DEFAULT_DIRECTORIES)
    options = text_list(item.get("options"), [])
    if not directories or options is None:
        return None, f"{label} ({host}): directories and options must be lists of text"
    name = clean_text(item.get("name") or host)
    entry = {"name": name, "host": host, "directories": directories, "options": options}
    return {**entry, "enabled": item.get("enabled") is not False}, ""


def load_entries(config_directory):
    """The entries of the config file and the messages about the entries that cannot be used."""
    path = Path(config_directory) / CONFIG_FILE
    if not path.exists():
        return [], []
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as problem:
        return [], [f"{CONFIG_FILE} cannot be read: {problem}"]
    if not isinstance(loaded, list):
        return [], [f"{CONFIG_FILE} must hold a list of remotes"]
    entries, problems, names = [], [], set()
    for position, item in enumerate(loaded, start=1):
        entry, problem = parse_entry(item, position)
        if entry and entry["name"] in names:
            entry, problem = None, f"entry {position}: the name {entry['name']} is used twice"
        if entry:
            names.add(entry["name"])
            entries.append(entry)
        else:
            problems.append(f"{CONFIG_FILE} {problem}")
    return entries, problems


def ssh_command(entry):
    options = ["-o", "BatchMode=yes", "-o", f"ConnectTimeout={CONNECT_SECONDS}", *entry["options"]]
    remote = ["sh", "-s", "--", *(shlex.quote(directory) for directory in entry["directories"])]
    return ["ssh", *options, "--", entry["host"], *remote]


def first_line(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0] if lines else ""


def read_output(entry, run):
    code, output, problem = run(ssh_command(entry), REMOTE_SCRIPT, TIMEOUT_SECONDS)
    if code != 0:
        raise SshError(first_line(problem) or f"ssh stopped with exit code {code}")
    return output


def split_records(output):
    """The text of each session file with the marker line that comes before it."""
    records, header, body = [], None, []
    for line in output.splitlines():
        if line.startswith(MARKER + " "):
            if header:
                records.append((header, "\n".join(body)))
            header, body = line[len(MARKER) + 1 :].split(" ", 3), []
        elif header:
            body.append(line)
    if header:
        records.append((header, "\n".join(body)))
    return records


def parse_record(header, text):
    try:
        document = json.loads(text)
    except ValueError:
        return None
    if len(header) != 4 or not isinstance(document, dict) or header[0] != "1":
        return None
    screen = header[2] if SCREEN_NAME.fullmatch(header[2]) else ""
    return {**document, "pid": header[1], "screen": screen, "directory": header[3]}


def iso_time(milliseconds):
    if not isinstance(milliseconds, (int, float)) or milliseconds <= 0:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(milliseconds / 1000))


def bucket_of(status):
    return {"busy": "working", "waiting": "blocked"}.get(status, "completed")


def title_of(document):
    name = clean_text(document.get("name") or "", 120)
    folder = Path(str(document.get("cwd") or "")).name
    return name or folder or str(document.get("sessionId", ""))


def link_of(document):
    bridge = str(document.get("bridgeSessionId") or "")
    return "https://claude.ai/code/session_" + bridge.split("_", 1)[-1] if bridge else ""


def session_summary(document):
    return {
        "id": str(document.get("sessionId", "")),
        "account": document["directory"],
        "title": title_of(document),
        "bucket": bucket_of(document.get("status")),
        "statusLine": str(document.get("cwd") or ""),
        "connected": True,
        "branch": "",
        "contextUsed": 0,
        "contextMax": 0,
        "updatedAt": iso_time(document.get("updatedAt")),
        "url": link_of(document),
        "screen": document["screen"],
    }


def sessions_of(output):
    parsed = (parse_record(header, text) for header, text in split_records(output))
    summaries = [session_summary(document) for document in parsed if document]
    return sorted(summaries, key=lambda item: item["updatedAt"], reverse=True)


def machine_of(entry, sessions):
    shown = sessions if entry["enabled"] else []
    return {
        "machineId": MACHINE_PREFIX + entry["name"],
        "label": entry["name"],
        "kind": "ssh",
        "host": entry["host"],
        "known": True,
        "enabled": entry["enabled"],
        "sessionCount": len(sessions),
        "sessions": shown,
    }


def fetch_machine(entry, run):
    """The machine entry and the error text of one remote. A remote that cannot be reached gives an error."""
    if not entry["enabled"]:
        return machine_of(entry, []), ""
    try:
        sessions = sessions_of(read_output(entry, run))
    except SshError as problem:
        return machine_of(entry, []), f"{entry['name']} ({entry['host']}): {problem}"
    return machine_of(entry, sessions), ""


def fetch_all(entries, run=run_ssh):
    """Ask all remotes at the same time. Returns the machines and the errors."""
    if not entries:
        return [], []
    with ThreadPoolExecutor(max_workers=min(len(entries), 8)) as pool:
        results = list(pool.map(lambda entry: fetch_machine(entry, run), entries))
    return [machine for machine, _ in results], [
        {"account": "ssh", "message": problem} for _, problem in results if problem
    ]


def attach_command(entry, screen):
    """The command for a local terminal: it shares the screen session with any other terminal that is attached."""
    if not SCREEN_NAME.fullmatch(screen):
        raise SshError("this session does not run in a screen session")
    return ["ssh", "-t", *entry["options"], "--", entry["host"], "screen", "-U", "-x", screen]


def prompt_text(text):
    """One line: a new line would send the prompt early, so each line break becomes a space."""
    return " ".join(str(text).split())[:PROMPT_LIMIT]


def send_prompt(entry, screen, text, run=run_ssh):
    """Type the text into the screen session of a session and press Enter. Returns whether it worked."""
    line = prompt_text(text)
    if not SCREEN_NAME.fullmatch(screen) or not line:
        return False
    options = ["-o", "BatchMode=yes", "-o", f"ConnectTimeout={CONNECT_SECONDS}", *entry["options"]]
    command = [
        "ssh",
        *options,
        "--",
        entry["host"],
        "sh",
        "-c",
        shlex.quote(SEND_SCRIPT),
        "hub-for-claude",
        shlex.quote(screen),
    ]
    code, _, _ = run(command, line, TIMEOUT_SECONDS)
    return code == 0

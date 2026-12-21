"""Running sessions: `<account>/sessions/<pid>.json`, kept only while that process is alive."""

import os
from pathlib import Path

from hub_for_claude.workflows.reading import read_json


def process_is_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False
    return True


def running_sessions(account_directory, is_alive, problems):
    sessions = []
    for path in sorted((Path(account_directory) / "sessions").glob("*.json")):
        document = read_json(path)
        if not isinstance(document, dict) or not document.get("sessionId") or "pid" not in document:
            problems.add(path.name, "a session file without sessionId or pid")
            continue
        if is_alive(document["pid"]):
            sessions.append(document)
    return sessions


def session_directory(account_directory, session_id):
    for path in (Path(account_directory) / "projects").glob(f"*/{session_id}"):
        if path.is_dir():
            return path
    return None


def project_name(cwd):
    """The folder name, like the Projects view shows it: `hoard` for `/mnt/data/personal/3d-printing/hoard`."""
    if not cwd:
        return ""
    if Path(cwd) == Path.home():
        return "Home folder"
    return Path(cwd).name


def session_entry(account, document, run_ids):
    cwd = document.get("cwd", "")
    folder = Path(cwd).name if cwd else ""
    return {
        "account": account,
        "sessionId": document["sessionId"],
        "pid": document.get("pid"),
        "name": document.get("name") or folder or document["sessionId"][:8],
        "cwd": cwd,
        "project": project_name(cwd),
        "status": document.get("status", ""),
        "entrypoint": document.get("entrypoint", ""),
        "startedAt": document.get("startedAt"),
        "updatedAt": document.get("updatedAt"),
        "runIds": run_ids,
    }

"""The uncommitted changes in the folder of a running session, read with git. Nothing is changed.

The folder always comes from the session file that Claude Code wrote, never from a request.
"""

import os
import subprocess
from fnmatch import fnmatch
from pathlib import Path

from hub_for_claude.workflows.activity import SAFE_ID
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.sessions import running_sessions

MAXIMUM_FILES = 100
MAXIMUM_DIFF_CHARACTERS = 20000
MAXIMUM_UNTRACKED_BYTES = 1_000_000
GIT_TIMEOUT_SECONDS = 15
HIDDEN_CONTENT = "The content of this file is not shown."
SECRET_FILE_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "*.p12", "id_rsa*", "id_ed25519*", "id_ecdsa*")
DIFF_OPTIONS = ("--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/")
NOT_A_REPOSITORY = {"repository": False, "files": [], "branch": "", "omitted": 0}


def run_git(folder, arguments):
    """The exit code and the text that git wrote. A git that hangs counts as a failure."""
    environment = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    command = ["git", "-c", "core.quotepath=false", "-c", "color.ui=false", *arguments]
    try:
        done = subprocess.run(command, cwd=folder, capture_output=True, timeout=GIT_TIMEOUT_SECONDS, env=environment)
    except (OSError, subprocess.TimeoutExpired):
        return 124, ""
    return done.returncode, done.stdout.decode("utf-8", errors="replace")


def find_running_session(account_directory, session_id, is_alive):
    """The session file of one running session, or None."""
    if not SAFE_ID.match(str(session_id)):
        return None
    for document in running_sessions(account_directory, is_alive, Problems()):
        if document["sessionId"] == session_id:
            return document
    return None


def find_session_folder(account_directory, session_id, is_alive):
    """The working folder of one running session, or None."""
    document = find_running_session(account_directory, session_id, is_alive)
    return (document.get("cwd") or None) if document else None


def is_secret_file(path):
    return any(fnmatch(Path(path).name, pattern) for pattern in SECRET_FILE_PATTERNS)


def path_from_header(header):
    """`a/x b/x` gives `x`. A rename is handled by its own lines, so both halves are the same here."""
    length = (len(header) - 5) // 2
    return header[2 : 2 + length]


def file_status(lines):
    starts = {"new file mode": "A", "deleted file mode": "D", "rename from": "R"}
    for line in lines:
        for start, status in starts.items():
            if line.startswith(start):
                return status
    return "M"


def line_value(lines, start):
    return next((line[len(start) :] for line in lines if line.startswith(start)), None)


def count_changes(lines):
    """Added and removed lines. Only the lines after the first `@@` count, so header lines never do."""
    started = False
    added = removed = 0
    for line in lines:
        if line.startswith("@@"):
            started = True
        elif started and line.startswith("+"):
            added += 1
        elif started and line.startswith("-"):
            removed += 1
    return added, removed


def cut(text):
    if len(text) <= MAXIMUM_DIFF_CHARACTERS:
        return text, False
    return text[:MAXIMUM_DIFF_CHARACTERS].rsplit("\n", 1)[0] + "\n", True


def file_entry(chunk):
    lines = chunk.split("\n")
    renamed_from, renamed_to = line_value(lines, "rename from "), line_value(lines, "rename to ")
    path = renamed_to or path_from_header(lines[0][len("diff --git ") :])
    binary = any(line.startswith(("Binary files", "GIT binary patch")) for line in lines)
    added, removed = count_changes(lines)
    diff, truncated = cut(chunk)
    entry = {
        "path": path,
        "oldPath": renamed_from,
        "status": file_status(lines),
        "additions": added,
        "deletions": removed,
        "binary": binary,
        "truncated": truncated,
        "diff": diff,
    }
    return {**entry, "diff": HIDDEN_CONTENT} if is_secret_file(path) else entry


def split_files(text):
    """One text chunk per file, each starting at its `diff --git` line."""
    chunks = []
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            chunks.append([])
        if chunks:
            chunks[-1].append(line)
    return ["\n".join(chunk) for chunk in chunks]


def untracked_entry(path, size):
    entry = {"path": path, "oldPath": None, "status": "A", "additions": 0, "deletions": 0, "binary": False}
    return {**entry, "truncated": size > MAXIMUM_UNTRACKED_BYTES, "diff": ""}


def untracked_file(root, path, git):
    full = Path(root) / path
    size = full.stat().st_size if full.is_file() else 0
    if is_secret_file(path) or size > MAXIMUM_UNTRACKED_BYTES:
        return untracked_entry(path, size) | ({"diff": HIDDEN_CONTENT} if is_secret_file(path) else {})
    _, text = git(root, ["diff", "--no-index", *DIFF_OPTIONS, "--", "/dev/null", path])
    chunks = split_files(text)
    return file_entry(chunks[0]) if chunks else untracked_entry(path, size)


def untracked_paths(root, git):
    _, text = git(root, ["ls-files", "--others", "--exclude-standard", "-z"])
    return [path for path in text.split("\0") if path]


def tracked_diff_arguments(root, git, base=None):
    """Against the base commit when there is one, else the last commit. Without a commit, only staged files count."""
    if base:
        return ["diff", base]
    code, _ = git(root, ["rev-parse", "--verify", "-q", "HEAD"])
    return ["diff", "HEAD"] if code == 0 else ["diff", "--cached"]


def branch_name(root, git):
    code, text = git(root, ["symbolic-ref", "--short", "-q", "HEAD"])
    return text.strip() if code == 0 else "(detached)"


def repository_root(folder, git):
    if not folder or not Path(folder).is_dir() or Path(folder) == Path.home():
        return None
    code, text = git(folder, ["rev-parse", "--show-toplevel"])
    return text.strip() if code == 0 and text.strip() else None


def read_changes(folder, git=run_git, base=None):
    """The files that differ from the last commit (or the base commit): staged, unstaged and new, at most MAXIMUM_FILES."""
    root = repository_root(folder, git)
    if root is None:
        return dict(NOT_A_REPOSITORY)
    _, text = git(root, [*tracked_diff_arguments(root, git, base), "-M", *DIFF_OPTIONS, "--"])
    files = [file_entry(chunk) for chunk in split_files(text)]
    paths = untracked_paths(root, git)
    room = max(MAXIMUM_FILES - len(files), 0)
    files += [untracked_file(root, path, git) for path in paths[:room]]
    omitted = max(len(files) - MAXIMUM_FILES, 0) + max(len(paths) - room, 0)
    files.sort(key=lambda entry: entry["path"])
    branch = branch_name(root, git)
    return {"repository": True, "root": root, "branch": branch, "files": files[:MAXIMUM_FILES], "omitted": omitted}

"""Review comments on a running session: a note on a diff line or on a terminal command, kept for the agent to read.

The comments live in one file per session, `<account>/hub-for-claude/comments/<session>.json`, outside the project
folder, so no project gets a stray file. The page writes them. The MCP server only reads them.
"""

import json
import os
import secrets
import time
from pathlib import Path

from hub_for_claude.workflows.activity import SAFE_ID

KINDS = ("diff", "command")
MAXIMUM_TEXT = 2000
MAXIMUM_CONTEXT = 600
MAXIMUM_PATH = 500
MAXIMUM_COMMENTS = 200


def comments_file(account_directory, session_id):
    if not SAFE_ID.match(str(session_id)):
        return None
    return Path(account_directory) / "hub-for-claude" / "comments" / f"{session_id}.json"


def read_comments(account_directory, session_id):
    path = comments_file(account_directory, session_id)
    if path is None or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [entry for entry in data if isinstance(entry, dict)] if isinstance(data, list) else []


def write_comments(account_directory, session_id, comments):
    path = comments_file(account_directory, session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(comments, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def clean_text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def clean_line(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 10_000_000 else None


def new_comment(fields, cwd, now, new_id):
    """A valid comment from the fields of a request, or None when the kind or the text is not usable."""
    text = clean_text(fields.get("text"), MAXIMUM_TEXT)
    if fields.get("kind") not in KINDS or not text:
        return None
    return {
        "id": new_id,
        "createdAt": now,
        "kind": fields["kind"],
        "path": clean_text(fields.get("path"), MAXIMUM_PATH),
        "line": clean_line(fields.get("line")),
        "context": clean_text(fields.get("context"), MAXIMUM_CONTEXT),
        "agent": clean_text(fields.get("agent"), MAXIMUM_PATH),
        "text": text,
        "cwd": cwd or "",
        "resolved": False,
    }


def add_comment(account_directory, session_id, fields, cwd, now=None, new_id=None):
    if comments_file(account_directory, session_id) is None:
        return None
    comments = read_comments(account_directory, session_id)
    if len(comments) >= MAXIMUM_COMMENTS:
        return None
    comment = new_comment(fields, cwd, now or int(time.time()), new_id or secrets.token_hex(4))
    if comment is None:
        return None
    write_comments(account_directory, session_id, [*comments, comment])
    return comment


def update_comment(account_directory, session_id, comment_id, resolved=None, remove=False):
    """Mark a comment resolved or open again, or remove it. False when there is no such comment."""
    comments = read_comments(account_directory, session_id)
    known = any(entry.get("id") == comment_id for entry in comments)
    if comments_file(account_directory, session_id) is None or not known:
        return False
    kept = [entry for entry in comments if entry.get("id") != comment_id]
    if not remove:
        kept = [{**entry, "resolved": bool(resolved)} if entry.get("id") == comment_id else entry for entry in comments]
    write_comments(account_directory, session_id, kept)
    return True


def open_comments(account_directory, folder=None):
    """Every open comment of every session in the account, newest last; only one folder when `folder` is given."""
    directory = Path(account_directory) / "hub-for-claude" / "comments"
    found = []
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        for entry in read_comments(account_directory, path.stem):
            if not entry.get("resolved") and (folder is None or entry.get("cwd") == folder):
                found.append({**entry, "session": path.stem})
    return sorted(found, key=lambda entry: entry.get("createdAt", 0))

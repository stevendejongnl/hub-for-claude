"""One git worktree and branch per task, so tasks that run in parallel never touch the same files."""

import re
from pathlib import Path

from hub_for_claude.workflows.session_changes import repository_root, run_git


def slug_of(text):
    words = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return words[:32].strip("-") or "task"


def head_commit(root, git=run_git):
    code, text = git(root, ["rev-parse", "HEAD"])
    return text.strip() if code == 0 and text.strip() else None


def create_worktree(directory, branch, target, git=run_git):
    """`(repository root, base commit)` after a new branch is checked out in `target`, or `(None, reason)`."""
    root = repository_root(directory, git)
    if root is None:
        return None, "This folder is not a git repository."
    base = head_commit(root, git)
    if base is None:
        return None, "The repository has no commit yet."
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    code, _ = git(root, ["worktree", "add", "-b", branch, str(target), base])
    return (root, base) if code == 0 else (None, "git could not make the worktree.")


def remove_worktree(root, target, git=run_git):
    """Without --force: a worktree with changes that are not committed stays."""
    code, _ = git(root, ["worktree", "remove", str(target)])
    return code == 0

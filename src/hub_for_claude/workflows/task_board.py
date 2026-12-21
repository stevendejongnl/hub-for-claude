"""The task board: tasks wait in a queue, and each one runs in its own worktree and session, a few at a time.

A task is running while a live session has the worktree as its folder. It is done when that session is idle or gone."""

import json
import os
import threading
import time
import uuid
from pathlib import Path

from hub_for_claude.workflows.session_changes import run_git
from hub_for_claude.workflows.task_worktree import create_worktree, remove_worktree, slug_of

STATES = ("queued", "running", "done", "failed", "cancelled")
START_GRACE_SECONDS = 120
IDLE_GRACE_SECONDS = 20
PARALLEL_LIMIT = 3


def load_tasks(path):
    try:
        loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [task for task in loaded if isinstance(task, dict) and task.get("id")] if isinstance(loaded, list) else []


def save_tasks(path, tasks):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = target.with_suffix(".writing")
    scratch.write_text(json.dumps(tasks, indent=2), encoding="utf-8")
    os.replace(scratch, target)


def title_of(prompt):
    first = prompt.strip().splitlines()[0] if prompt.strip() else "Task"
    return first[:80]


def new_task(account, directory, prompt, backend, now):
    return {
        "id": uuid.uuid4().hex[:8],
        "title": title_of(prompt),
        "prompt": prompt.strip(),
        "account": account,
        "directory": str(directory),
        "backend": backend,
        "status": "queued",
        "createdAt": now,
        "startedAt": None,
        "finishedAt": None,
        "branch": None,
        "worktree": None,
        "root": None,
        "base": None,
        "sessionId": None,
        "sawBusy": False,
        "idleSince": None,
        "error": "",
    }


def finish(task, status, now, error=""):
    task.update(status=status, finishedAt=now, error=error)


def session_of(task, sessions):
    """The live session whose folder is the worktree of the task."""
    for session in sessions:
        if session["account"] == task["account"] and session["cwd"] == task["worktree"]:
            return session
    return None


def follow_running(task, sessions, now):
    session = session_of(task, sessions)
    if session is None:
        seen = task["sessionId"] is not None
        if seen:
            return finish(task, "done", now)
        if now - task["startedAt"] > START_GRACE_SECONDS:
            finish(task, "failed", now, "The session did not start.")
        return
    task["sessionId"] = session["sessionId"]
    if session["status"] == "busy":
        task.update(sawBusy=True, idleSince=None)
        return
    task["idleSince"] = task["idleSince"] or now
    if task["sawBusy"] or now - task["idleSince"] >= IDLE_GRACE_SECONDS:
        finish(task, "done", now)


class TaskBoard:
    def __init__(self, path, worktree_root, sessions, launch, git=run_git, clock=time.time, limit=PARALLEL_LIMIT):
        self.path = Path(path)
        self.worktree_root = Path(worktree_root)
        self.sessions = sessions
        self.launch = launch
        self.git = git
        self.clock = clock
        self.limit = limit
        self.lock = threading.Lock()

    def tasks(self):
        with self.lock:
            return load_tasks(self.path)

    def has_work(self):
        """True while a task waits or runs: Hub stays up for it, even when no page is open."""
        return any(task["status"] in ("queued", "running") for task in self.tasks())

    def find(self, task_id):
        return next((task for task in self.tasks() if task["id"] == task_id), None)

    def add(self, account, directory, prompt, backend):
        with self.lock:
            tasks = load_tasks(self.path)
            task = new_task(account, directory, prompt, backend, self.clock())
            save_tasks(self.path, [*tasks, task])
            return task

    def cancel(self, task_id):
        return self.change(task_id, "queued", lambda task: finish(task, "cancelled", self.clock()))

    def forget(self, task_id, with_worktree):
        """Drop a task that is not running. With the worktree: only when git agrees that nothing is lost."""
        with self.lock:
            tasks = load_tasks(self.path)
            task = next((entry for entry in tasks if entry["id"] == task_id), None)
            if task is None or task["status"] in ("running", "queued"):
                return False
            if with_worktree and task["worktree"] and not remove_worktree(task["root"], task["worktree"], self.git):
                return False
            save_tasks(self.path, [entry for entry in tasks if entry["id"] != task_id])
            return True

    def change(self, task_id, required_status, action):
        with self.lock:
            tasks = load_tasks(self.path)
            task = next((entry for entry in tasks if entry["id"] == task_id), None)
            if task is None or task["status"] != required_status:
                return False
            action(task)
            save_tasks(self.path, tasks)
            return True

    def start(self, task):
        now = self.clock()
        name = f"hub/{task['id']}-{slug_of(task['title'])}"
        target = self.worktree_root / Path(task["directory"]).name / task["id"]
        root, base = create_worktree(task["directory"], name, target, self.git)
        if root is None:
            return finish(task, "failed", now, base)
        task.update(status="running", startedAt=now, branch=name, worktree=str(target.resolve()), root=root, base=base)
        if not self.launch(task):
            finish(task, "failed", now, "The terminal program did not start the session.")

    def tick(self):
        with self.lock:
            tasks = load_tasks(self.path)
            if not any(task["status"] in ("queued", "running") for task in tasks):
                return tasks
            sessions = self.sessions()
            now = self.clock()
            for task in tasks:
                if task["status"] == "running":
                    follow_running(task, sessions, now)
            room = max(self.limit - sum(task["status"] == "running" for task in tasks), 0)
            for task in [entry for entry in tasks if entry["status"] == "queued"][:room]:
                self.start(task)
            save_tasks(self.path, tasks)
            return tasks


def tick_forever(board, interval_seconds, report=print):
    """Run the board in the background. A problem in one round is reported, and the next round runs."""
    while True:
        try:
            board.tick()
        except Exception as problem:
            report(f"task board: {problem}")
        time.sleep(interval_seconds)

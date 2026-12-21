"""Build a fake home folder with Claude Code memory notes, for trying Hub for Claude and for screenshots.

    python examples/make_demo.py /tmp/hub-for-claude-demo            # two accounts: work and personal
    python examples/make_demo.py /tmp/hub-for-claude-demo --single   # one account, like most people

Then run the hub against it:

    HOME=/tmp/hub-for-claude-demo/home/alex hub-for-claude --root /tmp/hub-for-claude-demo/home/alex/.claude serve

Nothing here touches your real ~/.claude.
"""

import argparse
import base64
import json
import os
import shutil
import subprocess
import struct
import sys
import time
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from hub_for_claude.paths import sanitize  # noqa: E402
from hub_for_claude.sync import Layout, sync_all  # noqa: E402

DAY = 86400
NOTE = """---
name: {name}
description: {description}
metadata:
  type: {kind}
{scope}---

{body}
"""

NOTES = [
    # (account, project, file, type, description, scope, age in days, body)
    (
        "work",
        "shop",
        "feedback_run_tests_first",
        "feedback",
        "Run the whole test suite before saying a change is done",
        None,
        2,
        "Run `make test` before you report a change as finished.\n\n**Why:** a partial run once hid a broken checkout.\n\n"
        "**How to apply:** if the suite is slow, run it in the background and say so.",
    ),
    (
        "work",
        "shop",
        "reference_staging_deploy",
        "reference",
        "How a branch reaches the staging shop",
        None,
        12,
        "Merge to `main`, wait for the pipeline, then open `/admin/debug/` on staging to check the commit.\n\n"
        "See also [[feedback_run_tests_first]].",
    ),
    (
        "work",
        "shop",
        "project_checkout_rewrite",
        "project",
        "Checkout rewrite, phase one",
        None,
        160,
        "Phase one moves payment calls behind `PaymentGateway`. Phase two removes the old module in `~/projects/shop/legacy_checkout`.",
    ),
    (
        "work",
        "shop",
        "feedback_no_backup_files",
        "feedback",
        "Never create .bak files, git is the backup",
        None,
        9,
        "Do not create `.bak` or `.orig` files. Use git history.",
    ),
    ("personal", "shop", "feedback_no_bak_files", "feedback", "No bak files", None, 40, "No `.bak` files."),
    (
        "personal",
        "blog",
        "project_post_ideas",
        "project",
        "Post ideas for the blog",
        None,
        25,
        "- Why small functions help\n- A tour of my terminal set-up\n- Notes on moving a homelab to containers",
    ),
    (
        "personal",
        "blog",
        "reference_publish_steps",
        "reference",
        "How the blog is built and published",
        None,
        70,
        "Run `npm run build`, then push `public/` to the `pages` branch.",
    ),
    (
        "personal",
        "dotfiles",
        "user_editor_habits",
        "user",
        "Editor and shell preferences",
        None,
        5,
        "Uses neovim and zsh. Prefers short commit messages in the imperative mood.",
    ),
    (
        "personal",
        "old-prototype",
        "project_prototype_notes",
        "project",
        "Notes from a prototype that no longer exists",
        None,
        210,
        "The prototype lived in `~/projects/old-prototype` and was dropped.",
    ),
    (
        "personal",
        "dotfiles",
        "reference_old_setup",
        "reference",
        "Old machine set-up",
        None,
        120,
        "The config lived in `~/.old_dead_config/settings` before the move.",
    ),
    (
        "work",
        None,
        "feedback_reply_in_english",
        "feedback",
        "Reply in English, also when the question is in another language",
        "shared",
        3,
        "Answer in English.\n\n**Why:** teammates read the transcripts.\n\n**How to apply:** only switch language when the target text is in that language.",
    ),
    (
        "work",
        None,
        "feedback_small_functions",
        "feedback",
        "Small flat functions with full names",
        "shared",
        18,
        "Write small functions that do one thing. Avoid nesting. Use full words for names, not abbreviations.\n\n"
        "See also [[feedback_reply_in_english]] and [[feedback_missing_note]].",
    ),
]

UNINDEXED = {"reference_old_setup"}  # left out of MEMORY.md on purpose, so Health has something to show

FILES = {
    "shop": {
        "CLAUDE.md": "# Shop\n\nA small web shop.\n\n## Commands\n\n- `make test` runs the tests\n- `make lint` runs the linter\n",
        "AGENTS.md": "# Agents\n\nRead `CLAUDE.md` first. Keep changes small and run the tests.\n",
        ".claude/rules/naming.md": "# Naming\n\nUse full words. `order_total`, not `ot`.\n",
        ".claude/commands/check.md": "Run the tests and the linter, then summarise what failed.\n",
    },
    "blog": {"CLAUDE.md": "# Blog\n\nA static site. Posts live in `posts/`.\n"},
    "dotfiles": {"CLAUDE.md": "# Dotfiles\n\nShell and editor config. Do not touch `~/.ssh`.\n"},
}


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def age_file(path, days):
    moment = time.time() - days * DAY
    os.utime(path, (moment, moment))


def slug_for(home, project):
    return sanitize(str(home / "projects" / project)) if project else sanitize(str(home))


def write_projects(home):
    for project, files in FILES.items():
        for name, text in files.items():
            write_text(home / "projects" / project / name, text)


def write_note(config_dir, slug, row):
    _, _, filename, kind, description, scope, days, body = row
    scope_line = f"  scope: {scope}\n" if scope else ""
    text = NOTE.format(name=filename, description=description, kind=kind, scope=scope_line, body=body)
    path = config_dir / "projects" / slug / "memory" / f"{filename}.md"
    write_text(path, text)
    age_file(path, days)
    return path


def write_index(config_dir, slug, filenames):
    lines = [f"- [{name}]({name}.md) - {description}" for name, description in filenames]
    write_text(config_dir / "projects" / slug / "memory" / "MEMORY.md", "# Memory\n\n" + "\n".join(lines) + "\n")


def write_tools(config_dir, account):
    skill = config_dir / "skills" / "review" / "SKILL.md"
    write_text(
        skill,
        "---\nname: review\ndescription: Review the current diff for bugs and style problems.\n---\n\nRead the diff first.\n",
    )
    if account == "work":
        write_text(
            config_dir / "skills" / "deploy" / "SKILL.md",
            "---\nname: deploy\ndescription: Deploy the shop to the staging environment.\n---\n\nRun the pipeline.\n",
        )
        write_text(
            config_dir / "agents" / "tester.md",
            "---\nname: tester\ndescription: Writes missing tests.\n---\n\nWrite tests.\n",
        )
    write_text(config_dir / "commands" / "standup.md", "Summarise what changed since yesterday.\n")
    settings = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo session started"}]}]}}
    write_text(config_dir / "settings.json", json.dumps(settings, indent=2))
    servers = {
        "docs": {"type": "http", "url": "https://docs.example.com/mcp"},
        "files": {"command": "npx", "args": ["-y", "example-files-server", "--token", "not-a-real-token"]},
    }
    write_text(config_dir / ".claude.json", json.dumps({"mcpServers": servers}, indent=2))


def usage_event(days_ago, name, arguments):
    moment = datetime.now(timezone.utc) - timedelta(days=days_ago)
    block = {"type": "tool_use", "name": name, "input": arguments}
    return {"timestamp": moment.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "message": {"content": [block]}}


def write_usage(config_dir, account, slug):
    """A small fake transcript, so the tool cards have a status line to show."""
    events = [usage_event(day, "mcp__docs__search_pages", {}) for day in (0, 1, 1, 3, 12)]
    events += [usage_event(day, "mcp__docs__read_page", {}) for day in (1, 3, 30)]
    if account != "work":
        events += [usage_event(day, "Skill", {"skill": "review"}) for day in (1, 2, 2, 5, 9, 20, 40)]
    if account == "work":
        events += [usage_event(day, "Skill", {"skill": "deploy"}) for day in (4, 11)]
    path = config_dir / "projects" / slug / "session.jsonl"
    write_text(path, "\n".join(json.dumps(event) for event in events) + "\n")


def build_account(home, config_dir, account, single):
    write_tools(config_dir, account)
    rows = [(account, *row[1:5], None, *row[6:]) if single else row for row in NOTES if single or row[0] == account]
    by_slug = {}
    for row in rows:
        slug = slug_for(home, row[1])
        path = write_note(config_dir, slug, row)
        by_slug.setdefault(slug, []).append((path.stem, row[4]))
    write_usage(config_dir, account, next(iter(by_slug)))
    for slug, entries in by_slug.items():
        write_index(config_dir, slug, [entry for entry in entries if entry[0] not in UNINDEXED])


# ---------- sessions, agents and workflow runs, for the Sessions view ----------

# pid 1 always exists, so the demo sessions count as running for as long as the machine is up.
DEMO_PID = 1
AREAS = ("orders", "payments", "search", "accounts")
DEMO_TOOLS = (
    ("Read", {"file_path": "app/orders.py"}),
    ("Grep", {"pattern": "def total"}),
    ("Bash", {"command": "make test"}),
    ("Edit", {"file_path": "app/payments.py"}),
    ("Glob", {"pattern": "**/*_test.py"}),
)
DEMO_SCRIPT = """export const meta = {
  name: 'shop-audit',
  description: 'Audit the shop for bugs, verify each finding, then write a report',
  phases: [
    { title: 'Audit', detail: 'one auditor per area' },
    { title: 'Verify', detail: 'try to refute each finding' },
    { title: 'Report' },
  ],
}
"""


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def agent_transcript(started, tool_count, area, model="claude-sonnet-5-5", prompt=None):
    lines = [
        {
            "type": "user",
            "timestamp": stamp(started),
            "message": {"role": "user", "content": prompt or f"Audit the {area} area of the shop. Return findings."},
        }
    ]
    for number in range(tool_count):
        name, arguments = DEMO_TOOLS[(number + len(area)) % len(DEMO_TOOLS)]
        usage = {
            "input_tokens": 4,
            "cache_read_input_tokens": 18000 + 4000 * number,
            "cache_creation_input_tokens": 900,
            "output_tokens": 700,
        }
        content = [{"type": "tool_use", "id": f"tool{number}", "name": name, "input": arguments}]
        moment = started + timedelta(seconds=14 * (number + 1))
        lines.append(
            {
                "type": "assistant",
                "timestamp": stamp(moment),
                "message": {
                    "id": f"msg_{area}{number}",
                    "role": "assistant",
                    "model": model,
                    "content": content,
                    "usage": usage,
                },
            }
        )
    return "\n".join(json.dumps(line) for line in lines) + "\n"


ACCOUNTS_SOURCE = """from dataclasses import dataclass

from app.passwords import check_password


@dataclass
class Account:
    email: str
    password_hash: str
    locked: bool = False
    failed_logins: int = 0


def login(account, password):
    if account.locked:
        return False
    if check_password(password, account.password_hash):
        return True
    account.failed_logins += 1
    return False


def unlock(account):
    account.locked = False
"""
ACCOUNTS_PATCH = [
    {
        "oldStart": 14,
        "oldLines": 8,
        "newStart": 14,
        "newLines": 11,
        "lines": [
            " def login(account, password):",
            "     if account.locked:",
            "         return False",
            "     if check_password(password, account.password_hash):",
            "+        account.failed_logins = 0",
            "         return True",
            "     account.failed_logins += 1",
            "+    if account.failed_logins >= MAX_FAILED_LOGINS:",
            "+        account.locked = True",
            "     return False",
        ],
    }
]
FAILING_TESTS = """F..                                                                      [100%]
=================================== FAILURES ===================================
_______________________ test_account_locks_after_five_tries ____________________
    def test_account_locks_after_five_tries():
        account = Account("ana@example.com", hash_password("right"))
        for _ in range(5):
            login(account, "wrong")
>       assert account.locked
E       AssertionError: assert False
tests/test_accounts.py:21: AssertionError
FAILED tests/test_accounts.py::test_account_locks_after_five_tries
1 failed, 2 passed in 0.31s"""
UNLOCK_SCRIPT = """from pathlib import Path

path = Path("app/accounts.py")
text = path.read_text()
text = text.replace(
    "    account.locked = False\\n",
    "    account.locked = False\\n    account.failed_login_count = 0\\n",
)
path.write_text(text)"""
CHECK_SCRIPT = """from app.accounts import Account, login
from app.passwords import hash_password

account = Account("ana@example.com", hash_password("right"))
for attempt in range(1, 7):
    login(account, "wrong")
    print(attempt, account.failed_logins, account.locked)"""


def tool_call(moment, number, name, arguments):
    usage = {
        "input_tokens": 4,
        "cache_read_input_tokens": 18000 + 4000 * number,
        "cache_creation_input_tokens": 900,
        "output_tokens": 700,
    }
    content = [{"type": "tool_use", "id": f"story{number}", "name": name, "input": arguments}]
    return {
        "type": "assistant",
        "timestamp": stamp(moment),
        "message": {
            "id": f"msg_story{number}",
            "role": "assistant",
            "model": "claude-sonnet-5-5",
            "content": content,
            "usage": usage,
        },
    }


def tool_result(moment, number, text, result, is_error=False):
    block = {"type": "tool_result", "tool_use_id": f"story{number}", "content": text, "is_error": is_error}
    return {
        "type": "user",
        "timestamp": stamp(moment),
        "message": {"role": "user", "content": [block]},
        "toolUseResult": result,
    }


def story_steps():
    """The tool calls of one auditor, with results, so the IDE view has files, a patch and test runs to show."""
    source = "app/accounts.py"
    file = {
        "filePath": source,
        "content": ACCOUNTS_SOURCE.rstrip("\n"),
        "startLine": 1,
        "numLines": 24,
        "totalLines": 24,
    }
    test_command = "uv run pytest tests/test_accounts.py -q"
    return [
        ("Read", {"file_path": source}, "(file)", {"type": "text", "file": file}, False),
        ("Grep", {"pattern": "MAX_FAILED_LOGINS", "path": "app"}, "app/settings.py:7:MAX_FAILED_LOGINS = 5", {}, False),
        (
            "Bash",
            {"command": test_command, "description": "Run the account tests"},
            f"Exit code 1\n{FAILING_TESTS}",
            "Error",
            True,
        ),
        (
            "Edit",
            {
                "file_path": source,
                "old_string": "        return True",
                "new_string": "        account.failed_logins = 0\n        return True",
            },
            "ok",
            {"filePath": source, "structuredPatch": ACCOUNTS_PATCH},
            False,
        ),
        (
            "Bash",
            {"command": f"python3 - <<'EOF'\n{CHECK_SCRIPT}\nEOF", "description": "Check the lock by hand"},
            "1 1 False\n2 2 False\n3 3 False\n4 4 False\n5 5 True\n6 5 True",
            {
                "stdout": "1 1 False\n2 2 False\n3 3 False\n4 4 False\n5 5 True\n6 5 True",
                "stderr": "",
                "interrupted": False,
            },
            False,
        ),
        (
            "Bash",
            {
                "command": "sed -i 's/failed_logins/failed_login_count/g' app/accounts.py",
                "description": "Rename the counter",
            },
            "",
            {"stdout": "", "stderr": "", "interrupted": False},
            False,
        ),
        (
            "Bash",
            {"command": f"python3 - <<'EOF'\n{UNLOCK_SCRIPT}\nEOF", "description": "Reset the counter on unlock"},
            "",
            {"stdout": "", "stderr": "", "interrupted": False},
            False,
        ),
        ("Bash", {"command": "uv run pytest -q", "description": "Run all tests"}, None, None, False),
    ]


def story_transcript(started):
    lines = [
        {
            "type": "user",
            "timestamp": stamp(started),
            "message": {"role": "user", "content": "Audit the accounts area of the shop. Return findings."},
        }
    ]
    for number, (name, arguments, text, result, is_error) in enumerate(story_steps()):
        moment = started + timedelta(seconds=20 * number + 4)
        lines.append(tool_call(moment, number, name, arguments))
        if text is not None:
            lines.append(tool_result(moment + timedelta(seconds=3), number, text, result, is_error))
    return "\n".join(json.dumps(line) for line in lines) + "\n"


def write_live_run(session_directory, now):
    run_id = "wf_demo0001-live"
    run_directory = session_directory / "subagents" / "workflows" / run_id
    write_text(session_directory / "workflows" / "scripts" / f"shop-audit-{run_id}.js", DEMO_SCRIPT)
    journal = [{"type": "launched"}]
    plan = [("Audit", area, 6 if area != "accounts" else 3, area != "accounts") for area in AREAS]
    plan += [("Verify", area, 2, False) for area in AREAS[:2]]
    for number, (phase, area, tool_count, finished) in enumerate(plan):
        agent_id = f"ademo{number:012d}"
        label = f"{phase.lower()}:{area}"
        started = now - timedelta(minutes=4) + timedelta(seconds=5 * number + (100 if phase == "Verify" else 0))
        journal.append({"type": "started", "agentId": agent_id, "label": label, "phase": phase})
        story = area == "accounts" and phase == "Audit"
        transcript = story_transcript(started) if story else agent_transcript(started, tool_count, area)
        write_text(run_directory / f"agent-{agent_id}.jsonl", transcript)
        write_text(
            run_directory / f"agent-{agent_id}.meta.json",
            json.dumps({"description": label, "workflowPhase": phase, "model": "claude-sonnet-5-5"}),
        )
        if finished:
            journal.append(
                {
                    "type": "result",
                    "agentId": agent_id,
                    "result": {"findings": [{"id": f"{area}-001", "severity": "medium"}]},
                }
            )
    write_text(run_directory / "journal.jsonl", "\n".join(json.dumps(line) for line in journal) + "\n")


def write_finished_run(session_directory, now):
    run_id = "wf_demo0002-done"
    started = int((now - timedelta(hours=1)).timestamp() * 1000)
    progress = [
        {"type": "workflow_phase", "index": 1, "title": "Find"},
        {"type": "workflow_phase", "index": 2, "title": "Fix"},
    ]
    run_directory = session_directory / "subagents" / "workflows" / run_id
    for number, label in enumerate(("find:checkout", "find:emails", "fix:checkout", "fix:emails"), start=1):
        phase = 1 if label.startswith("find") else 2
        agent_started = now - timedelta(hours=1) + timedelta(minutes=phase, seconds=3 * number)
        transcript = agent_transcript(agent_started, 8 + number, label, "claude-opus-5-5", f"Do the {label} step.")
        write_text(run_directory / f"agent-adone{number:012d}.jsonl", transcript)
        progress.append(
            {
                "type": "workflow_agent",
                "index": number,
                "label": label,
                "phaseIndex": phase,
                "phaseTitle": ("Find", "Fix")[phase - 1],
                "agentId": f"adone{number:012d}",
                "model": "claude-opus-5-5",
                "state": "done",
                "queuedAt": started + 60000 * phase,
                "startedAt": started + 60000 * phase + 3000 * number,
                "durationMs": 90000,
                "tokens": 40000 + 5000 * number,
                "toolCalls": 8 + number,
                "lastToolName": "Bash",
                "lastToolSummary": "make test",
                "promptPreview": f"Do the {label} step.",
                "resultPreview": '{"done": true}',
            }
        )
    document = {
        "runId": run_id,
        "workflowName": "checkout-fixes",
        "summary": "Find and fix checkout bugs",
        "status": "completed",
        "startTime": started,
        "durationMs": 240000,
        "phases": [{"title": "Find", "detail": "one finder per area"}, {"title": "Fix"}],
        "workflowProgress": progress,
        "logs": ["fixed 2 of 2"],
    }
    write_text(session_directory / "workflows" / f"{run_id}.json", json.dumps(document, indent=1))


def write_main_agent(session_directory, now, minutes_ago, tool_count, model, prompt):
    started = now - timedelta(minutes=minutes_ago)
    transcript = agent_transcript(started, tool_count, "main", model, prompt)
    write_text(session_directory.with_suffix(".jsonl"), transcript)


def write_plain_agent(session_directory, now, agent_id, minutes_ago, tool_count, meta):
    """A subagent that the Agent tool started outside a workflow."""
    started = now - timedelta(minutes=minutes_ago)
    transcript = agent_transcript(started, tool_count, agent_id, "claude-haiku-5-5", meta["description"])
    path = session_directory / "subagents" / f"agent-{agent_id}.jsonl"
    write_text(path, transcript)
    write_text(path.with_name(f"agent-{agent_id}.meta.json"), json.dumps(meta))
    return path


def write_plain_agents(session_directory, now):
    done = write_plain_agent(
        session_directory,
        now,
        "aplain000000000001",
        30,
        5,
        {"agentType": "Explore", "description": "Find the checkout tests", "finished": True},
    )
    age_file(done, 0.02)
    write_plain_agent(
        session_directory,
        now,
        "aplain000000000002",
        3,
        4,
        {"agentType": "general-purpose", "description": "Check the payment retries", "requestShape": "background"},
    )


def write_session(config_dir, home, session_id, project, name, status, now, minutes_ago, entrypoint="cli"):
    started = int((now - timedelta(minutes=minutes_ago)).timestamp() * 1000)
    document = {
        "pid": DEMO_PID,
        "sessionId": session_id,
        "cwd": str(home / "projects" / project),
        "startedAt": started,
        "kind": "interactive",
        "entrypoint": entrypoint,
        "name": name,
        "status": status,
        "updatedAt": started,
    }
    write_text(config_dir / "sessions" / f"{session_id[:8]}.json", json.dumps(document))
    return config_dir / "projects" / slug_for(home, project) / session_id


CHANGE_BEFORE = {
    "app/orders.py": "def total(lines):\n    return sum(line.price for line in lines)\n\n\ndef shipping(order):\n    return 5\n",
    "app/tax.py": "RATE = 0.21\n",
    "notes.md": "# Shop\n",
}
CHANGE_AFTER = {
    "app/orders.py": "def total(lines):\n    return round(sum(line.price for line in lines), 2)\n\n\ndef shipping(order):\n    return 0 if order.free else 5\n",
    "app/discount.py": "def apply(total, code):\n    return total * 0.9 if code == 'SPRING' else total\n",
}


def git_in(folder, *arguments):
    identity = ["-c", "user.name=Alex", "-c", "user.email=alex@example.com", "-c", "init.defaultBranch=main"]
    subprocess.run(["git", *identity, *arguments], cwd=folder, check=True, capture_output=True)


def write_demo_changes(home):
    """Make the busy session's folder a git repository with some uncommitted edits, for the Changes view."""
    if not shutil.which("git"):
        return
    folder = home / "projects" / "shop"
    for name, text in CHANGE_BEFORE.items():
        write_text(folder / name, text)
    git_in(folder, "init", "-q")
    git_in(folder, "add", ".")
    git_in(folder, "commit", "-q", "-m", "Start of the shop")
    git_in(folder, "checkout", "-q", "-b", "fix-order-total")
    for name, text in CHANGE_AFTER.items():
        write_text(folder / name, text)
    (folder / "app" / "tax.py").unlink()


def write_demo_comments(home, root, session_id, now):
    """Two review comments on the busy session, one on a diff line and one on a command, for the Code tab."""
    folder = str(home / "projects" / "shop")
    base = {"cwd": folder, "agent": "Shop audit", "resolved": False}
    comments = [
        {**base, "id": "c1a2b3c4", "kind": "diff", "path": "app/orders.py", "line": 2, "createdAt": int(now.timestamp()) - 300,
         "context": "return round(sum(line.price for line in lines), 2)", "text": "Round half up here, the shop never rounds to even."},
        {**base, "id": "d5e6f7a8", "kind": "command", "path": "", "line": None, "createdAt": int(now.timestamp()) - 120,
         "context": "uv run pytest -q", "text": "Run only the accounts tests first, the full suite takes ten minutes."},
    ]
    write_text(root / "accounts" / "work" / "hub-for-claude" / "comments" / f"{session_id}.json", json.dumps(comments, indent=2))


def demo_task(task_id, prompt, status, now, **fields):
    task = {
        "id": task_id, "title": prompt, "prompt": prompt, "account": "work", "directory": str(fields.pop("directory")),
        "backend": "tmux", "status": status, "createdAt": now - 900, "startedAt": None, "finishedAt": None,
        "branch": None, "worktree": None, "root": None, "base": None, "sessionId": None, "sawBusy": False,
        "idleSince": None, "error": "",
    }
    task.update(fields)
    return task


def write_demo_tasks(home):
    """Two finished tasks for the task board: one with a diff to look at, and one that did not start."""
    if not shutil.which("git"):
        return
    folder = home / "projects" / "shop"
    base = subprocess.run(["git", "rev-parse", "main"], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()
    now = datetime.now(timezone.utc).timestamp()
    done = demo_task(
        "4c1e7a02", "Round the order total and give free shipping on free orders", "done", now, directory=folder,
        startedAt=now - 840, finishedAt=now - 300, branch="fix-order-total", worktree=str(folder), root=str(folder), base=base,
        sessionId="5e55a0d1-0000-4000-8000-000000000003",
    )
    failed = demo_task(
        "9b2d5f10", "Add a discount code field to the checkout", "failed", now, directory=folder,
        startedAt=now - 600, finishedAt=now - 480, error="The session did not start.",
    )
    write_text(home / ".local" / "state" / "hub-for-claude" / "tasks.json", json.dumps([done, failed], indent=2))


def write_workflows(home, root):
    """A busy work session with plain agents, a live and a finished run, and an idle personal session."""
    now = datetime.now(timezone.utc)
    work = write_session(
        root / "accounts" / "work", home, "5e55a0d1-0000-4000-8000-000000000001", "shop", "Shop audit", "busy", now, 50
    )
    write_demo_changes(home)
    write_demo_tasks(home)
    write_demo_comments(home, root, "5e55a0d1-0000-4000-8000-000000000001", now)
    write_main_agent(work, now, 50, 9, "claude-opus-5-5", "Audit the shop and fix what you find.")
    write_plain_agents(work, now)
    write_live_run(work, now)
    write_finished_run(work, now)
    blog = write_session(
        root / "accounts" / "personal",
        home,
        "5e55a0d1-0000-4000-8000-000000000002",
        "blog",
        "Blog posts",
        "idle",
        now,
        8,
        "t3-code",
    )
    write_main_agent(blog, now, 8, 4, "claude-sonnet-5-5", "Draft a post about the new search page.")


def demo_png(width, height, colour):
    """A small plain PNG, so the demo needs no image library."""
    row = b"\x00" + bytes(colour) * width
    raw = zlib.compress(row * height)

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


def image_message(moment, colour, text):
    data = base64.b64encode(demo_png(320, 200, colour)).decode()
    content = [{"type": "text", "text": text}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}]
    return {"type": "user", "timestamp": stamp(moment), "message": {"role": "user", "content": content}}


def write_call(moment, number, path):
    return tool_call(moment, number, "Write", {"file_path": str(path), "content": "demo"})


def append_lines(path, lines, folder):
    """Compact JSON, because the media index looks for markers such as "name":"Write" in the raw line."""
    with open(path, "a") as handle:
        handle.write("\n".join(json.dumps({**line, "cwd": str(folder)}, separators=(",", ":")) for line in lines) + "\n")


def write_demo_media(home, root):
    """Pasted images, a screenshot and a created file in the two demo sessions, and shared pastes in both accounts."""
    now = datetime.now(timezone.utc)
    work_slug, blog_slug = slug_for(home, "shop"), slug_for(home, "blog")
    chart = home / "projects" / "shop" / "audit-chart.png"
    blog_cover = home / "projects" / "blog" / "cover.png"
    for path, colour in ((chart, (60, 90, 190)), (blog_cover, (30, 140, 100))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(demo_png(320, 200, colour))
    work = root / "accounts" / "work" / "projects" / work_slug / "5e55a0d1-0000-4000-8000-000000000001.jsonl"
    blog = root / "accounts" / "personal" / "projects" / blog_slug / "5e55a0d1-0000-4000-8000-000000000002.jsonl"
    append_lines(work, [image_message(now - timedelta(minutes=30), (200, 120, 60), "This is the checkout page that fails."), write_call(now - timedelta(minutes=12), 90, chart)], home / "projects" / "shop")
    append_lines(blog, [image_message(now - timedelta(minutes=6), (90, 70, 170), "Use this as the header."), write_call(now - timedelta(minutes=4), 91, blog_cover)], home / "projects" / "blog")
    for account, name, text in (("work", "9c1d7a52e0b4f8a1.txt", "Stack trace from the failed checkout run."), ("personal", "4be08f3a77c21d90.txt", "Draft intro for the search page post.")):
        write_text(root / "accounts" / account / "paste-cache" / name, text + "\n")


def build(destination, single):
    home = destination / "home" / "alex"
    root = home / ".claude"
    write_projects(home)
    if single:
        build_account(home, root, "default", True)
        return home, root
    for account in ("work", "personal"):
        build_account(home, root / "accounts" / account, account, False)
    write_workflows(home, root)
    write_demo_media(home, root)
    sync_all(Layout(root))
    return home, root


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--single", action="store_true", help="one account directly in ~/.claude")
    arguments = parser.parse_args()
    destination = arguments.destination.resolve()
    home, root = build(destination, arguments.single)
    print(f"Demo home: {home}")
    print(f"Run: HOME={home} hub-for-claude --root {root} serve")


if __name__ == "__main__":
    main()

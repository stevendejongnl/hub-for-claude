"""Build a fake home folder with Claude Code memory notes, for trying Hub for Claude and for screenshots.

    python examples/make_demo.py /tmp/hub-for-claude-demo            # two accounts: work and personal
    python examples/make_demo.py /tmp/hub-for-claude-demo --single   # one account, like most people

Then run the hub against it:

    HOME=/tmp/hub-for-claude-demo/home/alex hub-for-claude --root /tmp/hub-for-claude-demo/home/alex/.claude serve

Nothing here touches your real ~/.claude.
"""

import argparse
import json
import os
import sys
import time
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
    ("work", "shop", "feedback_run_tests_first", "feedback", "Run the whole test suite before saying a change is done", None, 2,
     "Run `make test` before you report a change as finished.\n\n**Why:** a partial run once hid a broken checkout.\n\n"
     "**How to apply:** if the suite is slow, run it in the background and say so."),
    ("work", "shop", "reference_staging_deploy", "reference", "How a branch reaches the staging shop", None, 12,
     "Merge to `main`, wait for the pipeline, then open `/admin/debug/` on staging to check the commit.\n\n"
     "See also [[feedback_run_tests_first]]."),
    ("work", "shop", "project_checkout_rewrite", "project", "Checkout rewrite, phase one", None, 160,
     "Phase one moves payment calls behind `PaymentGateway`. Phase two removes the old module in `~/projects/shop/legacy_checkout`."),
    ("work", "shop", "feedback_no_backup_files", "feedback", "Never create .bak files, git is the backup", None, 9,
     "Do not create `.bak` or `.orig` files. Use git history."),
    ("personal", "shop", "feedback_no_bak_files", "feedback", "No bak files", None, 40,
     "No `.bak` files."),
    ("personal", "blog", "project_post_ideas", "project", "Post ideas for the blog", None, 25,
     "- Why small functions help\n- A tour of my terminal set-up\n- Notes on moving a homelab to containers"),
    ("personal", "blog", "reference_publish_steps", "reference", "How the blog is built and published", None, 70,
     "Run `npm run build`, then push `public/` to the `pages` branch."),
    ("personal", "dotfiles", "user_editor_habits", "user", "Editor and shell preferences", None, 5,
     "Uses neovim and zsh. Prefers short commit messages in the imperative mood."),
    ("personal", "old-prototype", "project_prototype_notes", "project", "Notes from a prototype that no longer exists", None, 210,
     "The prototype lived in `~/projects/old-prototype` and was dropped."),
    ("personal", "dotfiles", "reference_old_setup", "reference", "Old machine set-up", None, 120,
     "The config lived in `~/.old_dead_config/settings` before the move."),
    ("work", None, "feedback_reply_in_english", "feedback", "Reply in English, also when the question is in another language", "shared", 3,
     "Answer in English.\n\n**Why:** teammates read the transcripts.\n\n**How to apply:** only switch language when the target text is in that language."),
    ("work", None, "feedback_small_functions", "feedback", "Small flat functions with full names", "shared", 18,
     "Write small functions that do one thing. Avoid nesting. Use full words for names, not abbreviations.\n\n"
     "See also [[feedback_reply_in_english]] and [[feedback_missing_note]]."),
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
    write_text(skill, "---\nname: review\ndescription: Review the current diff for bugs and style problems.\n---\n\nRead the diff first.\n")
    if account == "work":
        write_text(config_dir / "skills" / "deploy" / "SKILL.md",
                   "---\nname: deploy\ndescription: Deploy the shop to the staging environment.\n---\n\nRun the pipeline.\n")
        write_text(config_dir / "agents" / "tester.md", "---\nname: tester\ndescription: Writes missing tests.\n---\n\nWrite tests.\n")
    write_text(config_dir / "commands" / "standup.md", "Summarise what changed since yesterday.\n")
    settings = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo session started"}]}]}}
    write_text(config_dir / "settings.json", json.dumps(settings, indent=2))
    servers = {"docs": {"type": "http", "url": "https://docs.example.com/mcp"},
               "files": {"command": "npx", "args": ["-y", "example-files-server", "--token", "not-a-real-token"]}}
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


# ---------- workflow runs, for the Workflows view ----------

# pid 1 always exists, so the demo sessions count as running for as long as the machine is up.
DEMO_PID = 1
AREAS = ("orders", "payments", "search", "accounts")
DEMO_TOOLS = (("Read", {"file_path": "app/orders.py"}), ("Grep", {"pattern": "def total"}), ("Bash", {"command": "make test"}),
              ("Edit", {"file_path": "app/payments.py"}), ("Glob", {"pattern": "**/*_test.py"}))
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


def agent_transcript(started, tool_count, area):
    lines = [{"type": "user", "timestamp": stamp(started), "message": {"role": "user", "content": f"Audit the {area} area of the shop. Return findings."}}]
    for number in range(tool_count):
        name, arguments = DEMO_TOOLS[(number + len(area)) % len(DEMO_TOOLS)]
        usage = {"input_tokens": 4, "cache_read_input_tokens": 18000 + 4000 * number, "cache_creation_input_tokens": 900, "output_tokens": 700}
        content = [{"type": "tool_use", "id": f"tool{number}", "name": name, "input": arguments}]
        moment = started + timedelta(seconds=14 * (number + 1))
        lines.append({"type": "assistant", "timestamp": stamp(moment), "message": {"role": "assistant", "content": content, "usage": usage}})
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
        write_text(run_directory / f"agent-{agent_id}.jsonl", agent_transcript(started, tool_count, area))
        write_text(run_directory / f"agent-{agent_id}.meta.json", json.dumps({"description": label, "workflowPhase": phase, "model": "claude-sonnet-5-5"}))
        if finished:
            journal.append({"type": "result", "agentId": agent_id, "result": {"findings": [{"id": f"{area}-001", "severity": "medium"}]}})
    write_text(run_directory / "journal.jsonl", "\n".join(json.dumps(line) for line in journal) + "\n")


def write_finished_run(session_directory, now):
    run_id = "wf_demo0002-done"
    started = int((now - timedelta(hours=1)).timestamp() * 1000)
    progress = [{"type": "workflow_phase", "index": 1, "title": "Find"}, {"type": "workflow_phase", "index": 2, "title": "Fix"}]
    for number, label in enumerate(("find:checkout", "find:emails", "fix:checkout", "fix:emails"), start=1):
        phase = 1 if label.startswith("find") else 2
        progress.append({"type": "workflow_agent", "index": number, "label": label, "phaseIndex": phase, "phaseTitle": ("Find", "Fix")[phase - 1],
                         "agentId": f"adone{number:012d}", "model": "claude-opus-5-5", "state": "done", "queuedAt": started + 60000 * phase,
                         "startedAt": started + 60000 * phase + 3000 * number, "durationMs": 90000, "tokens": 40000 + 5000 * number,
                         "toolCalls": 8 + number, "lastToolName": "Bash", "lastToolSummary": "make test",
                         "promptPreview": f"Do the {label} step.", "resultPreview": '{"done": true}'})
    document = {"runId": run_id, "workflowName": "checkout-fixes", "summary": "Find and fix checkout bugs", "status": "completed",
                "startTime": started, "durationMs": 240000, "phases": [{"title": "Find", "detail": "one finder per area"}, {"title": "Fix"}],
                "workflowProgress": progress, "logs": ["fixed 2 of 2"]}
    write_text(session_directory / "workflows" / f"{run_id}.json", json.dumps(document, indent=1))


def write_session(config_dir, home, session_id, project, name, status, now, minutes_ago):
    started = int((now - timedelta(minutes=minutes_ago)).timestamp() * 1000)
    document = {"pid": DEMO_PID, "sessionId": session_id, "cwd": str(home / "projects" / project), "startedAt": started,
                "kind": "interactive", "entrypoint": "cli", "name": name, "status": status, "updatedAt": started}
    write_text(config_dir / "sessions" / f"{session_id[:8]}.json", json.dumps(document))
    return config_dir / "projects" / slug_for(home, project) / session_id


def write_workflows(home, root):
    """A busy work session with a live and a finished run, and an idle personal session."""
    now = datetime.now(timezone.utc)
    work = write_session(root / "accounts" / "work", home, "5e55a0d1-0000-4000-8000-000000000001", "shop", "Shop audit", "busy", now, 50)
    write_live_run(work, now)
    write_finished_run(work, now)
    write_session(root / "accounts" / "personal", home, "5e55a0d1-0000-4000-8000-000000000002", "blog", "Blog posts", "idle", now, 8)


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

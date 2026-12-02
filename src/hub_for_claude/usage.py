"""Count how often skills, skill scripts, MCP servers, agents and commands were used, from the session transcripts.

Transcripts are read-only input. Each transcript is scanned once and the result is cached by file size and
modification time, so a later scan only reads files that changed. Only counts, dates and tool names are kept:
no prompts, no replies, no file contents.
"""

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

CACHE_VERSION = 3
PREFILTER = ('"Skill"', '"Agent"', '"Task"', '"mcp__', "<command-name>", "skills/")
COMMAND_PATTERN = re.compile(r"<command-name>/?([^<\s]+)</command-name>")
AGENT_TOOLS = ("Agent", "Task")
SCRIPT_PATTERN = re.compile(
    r"""(?:^|[;&|(\n]\s*(?:\w+=\S*\s+)*|\b(?:bash|sh|zsh|python3?|node|uv\s+run)\s+(?:-\S+\s+)*)"""
    r"""["']?[^\s"';&|()]*\.claude[^\s"';&|()]*/skills/([\w.-]+)/[^\s"';&|()]+\.(?:sh|py|mjs|js)\b"""
)
BUILT_IN_COMMANDS = frozenset(
    "add-dir agents autocompact bug chrome clear compact config context cost design-login doctor effort exit "
    "export fast goal help hooks ide login logout mcp memory model permissions plugin rate-limit-options "
    "release-notes reload-plugins rename resume rewind status statusline theme upgrade usage usage-credits "
    "vim".split()
)
RECENT_DAYS = 30


def normal(name):
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")


def bump(stats, key, day, tool=None):
    entry = stats.setdefault(key, {"count": 0, "last": "", "days": {}, "tools": {}})
    entry["count"] += 1
    entry["last"] = max(entry["last"], day)
    entry["days"][day[:10]] = entry["days"].get(day[:10], 0) + 1
    if tool:
        entry["tools"][tool] = entry["tools"].get(tool, 0) + 1


def keys_for_block(block):
    name = block.get("name", "")
    arguments = block.get("input") or {}
    if name == "Skill" and arguments.get("skill"):
        return [(f"skill:{arguments['skill']}", None), (f"command:{arguments['skill']}", None)]
    if name in AGENT_TOOLS and arguments.get("subagent_type"):
        return [(f"agent:{arguments['subagent_type']}", None)]
    if name == "Bash":
        folders = SCRIPT_PATTERN.findall(str(arguments.get("command", "")))
        return [(f"script:{folder}", None) for folder in sorted(set(folders))]
    if name.startswith("mcp__"):
        server, _, tool = name[5:].partition("__")
        return [(f"mcp:{normal(server)}", tool)]
    return []


def count_commands(text, day, stats):
    """A typed slash command can be a skill. The commands built into Claude Code are not."""
    for command in COMMAND_PATTERN.findall(text):
        bump(stats, f"command:{command}", day)
        if command not in BUILT_IN_COMMANDS:
            bump(stats, f"skill:{command}", day)


def scan_event(event, stats):
    day = str(event.get("timestamp") or "")
    if not day:
        return
    content = (event.get("message") or {}).get("content")
    if isinstance(content, str):
        count_commands(content, day, stats)
        return
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            for key, tool in keys_for_block(block):
                bump(stats, key, day, tool)
        elif isinstance(block, dict) and block.get("type") == "text":
            count_commands(str(block.get("text", "")), day, stats)


def scan_file(path):
    stats = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not any(marker in line for marker in PREFILTER):
                continue
            try:
                scan_event(json.loads(line), stats)
            except ValueError:
                continue
    return stats


def merge_stats(total, stats, account, slug):
    for key, entry in stats.items():
        into = total.setdefault(key, {"count": 0, "last": "", "first": "", "days": {}, "tools": {},
                                      "accounts": set(), "projects": set()})
        into["count"] += entry["count"]
        into["last"] = max(into["last"], entry["last"])
        first = min(entry["days"]) if entry["days"] else ""
        into["first"] = min(filter(None, [into["first"], first]), default="")
        for day, number in entry["days"].items():
            into["days"][day] = into["days"].get(day, 0) + number
        for tool, number in entry["tools"].items():
            into["tools"][tool] = into["tools"].get(tool, 0) + number
        into["accounts"].add(account)
        into["projects"].add(slug)


def summarize(entry, today=None):
    today = today or datetime.now(timezone.utc).date()
    recent = sorted(str(today - timedelta(days=offset)) for offset in range(RECENT_DAYS))
    top_tools = sorted(entry["tools"].items(), key=lambda pair: -pair[1])[:5]
    return {
        "count": entry["count"],
        "last": entry["last"],
        "first": entry["first"],
        "recent": sum(entry["days"].get(day, 0) for day in recent),
        "days_used": len(entry["days"]),
        "projects": len(entry["projects"]),
        "accounts": sorted(entry["accounts"]),
        "top_tools": [{"name": name, "count": number} for name, number in top_tools],
    }


class UsageIndex:
    """Scans transcripts in a background thread and keeps the per-file results in memory and on disk."""

    def __init__(self, layout, cache_path=None, reader=scan_file):
        self.layout = layout
        self.reader = reader
        self.cache_path = Path(cache_path) if cache_path else None
        self.files = self.load_cache()
        self.lock = threading.Lock()
        self.thread = None
        self.done = 0
        self.total = 0
        self.finished = False

    def load_cache(self):
        if not self.cache_path or not self.cache_path.is_file():
            return {}
        try:
            loaded = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return loaded.get("files", {}) if loaded.get("version") == CACHE_VERSION else {}

    def save_cache(self):
        if not self.cache_path:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({"version": CACHE_VERSION, "files": self.files})
        self.cache_path.write_text(text, encoding="utf-8")

    def transcripts(self):
        found = []
        for account, root in self.layout.account_dirs().items():
            for path in (root / "projects").glob("*/**/*.jsonl"):
                found.append((account, path.relative_to(root / "projects").parts[0], path))
        return found

    def scan(self):
        found = self.transcripts()
        self.total, self.done = len(found), 0
        seen = set()
        for account, slug, path in found:
            seen.add(str(path))
            self.scan_one(account, slug, path)
            self.done += 1
        with self.lock:
            self.files = {name: record for name, record in self.files.items() if name in seen}
            self.finished = True
        self.save_cache()

    def scan_one(self, account, slug, path):
        try:
            status = path.stat()
        except OSError:
            return
        signature = [status.st_size, status.st_mtime_ns]
        known = self.files.get(str(path))
        if known and known["signature"] == signature:
            return
        record = {"signature": signature, "account": account, "slug": slug, "stats": self.reader(path)}
        with self.lock:
            self.files[str(path)] = record

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.finished = False
        self.thread = threading.Thread(target=self.scan, daemon=True)
        self.thread.start()

    def totals(self):
        total = {}
        with self.lock:
            records = list(self.files.values())
        for record in records:
            merge_stats(total, record["stats"], record["account"], record["slug"])
        return total

    def snapshot(self):
        running = bool(self.thread and self.thread.is_alive())
        summary = {key: summarize(entry) for key, entry in self.totals().items()}
        return {"ready": self.finished and not running, "done": self.done, "total": self.total, "usage": summary}

"""The main agent of a session and its plain subagents, the ones the Agent tool starts outside a workflow.

The main transcript is `projects/<project>/<session>.jsonl`. A plain subagent writes
`<session>/subagents/agent-<id>.jsonl` and `agent-<id>.meta.json`. Newer Claude Code versions set
`finished` in the meta file. Without that flag, an agent counts as running while its transcript
changed in the last two minutes.
"""

import time
from pathlib import Path

from hub_for_claude.workflows.reading import read_json
from hub_for_claude.workflows.runs import last_tool

AGENTS_PER_SESSION = 40
RECENT_WRITE_MS = 120_000


def now_milliseconds():
    return int(time.time() * 1000)


def main_transcript(account_directory, session_id):
    for path in (Path(account_directory) / "projects").glob(f"*/{session_id}.jsonl"):
        if path.is_file():
            return path
    return None


def changed_at(path):
    try:
        return int(path.stat().st_mtime * 1000)
    except OSError:
        return 0


def usage_fields(stats):
    return {
        "tokens": stats["tokens"],
        "toolCalls": stats["toolCalls"],
        "lastToolName": last_tool(stats["tools"], "name"),
        "lastToolSummary": last_tool(stats["tools"], "summary"),
        "tools": stats["tools"],
        "usage": stats["usage"],
        "cost": stats["cost"],
        "priced": stats["priced"],
        "promptPreview": stats["prompt"],
        "limit": stats["limit"],
    }


def main_agent(path, document, reader):
    stats = reader.read(path)
    running = document.get("status") == "busy"
    return {
        "agentId": "main",
        "label": "main",
        "agentType": "main",
        "model": stats["model"],
        "state": "running" if running else "idle",
        "background": False,
        "startedAt": stats["firstAt"] or document.get("startedAt"),
        "endedAt": None,
        **usage_fields(stats),
    }


def subagent_state(meta, path, now):
    if meta.get("finished") is True:
        return "done"
    return "running" if now - changed_at(path) < RECENT_WRITE_MS else "done"


def subagent(path, reader, now):
    meta = read_json(path.with_name(path.stem + ".meta.json"))
    meta = meta if isinstance(meta, dict) else {}
    stats = reader.read(path)
    state = subagent_state(meta, path, now)
    model = meta.get("model") if meta.get("model") not in (None, "", "inherit") else stats["model"]
    return {
        "agentId": path.stem.removeprefix("agent-"),
        "label": meta.get("description") or meta.get("agentType") or path.stem,
        "agentType": meta.get("agentType", ""),
        "model": model or "",
        "state": state,
        "background": meta.get("requestShape") == "background",
        "startedAt": stats["firstAt"],
        "endedAt": stats["lastAt"] if state == "done" else None,
        **usage_fields(stats),
    }


def agent_start(agent):
    return agent["startedAt"] or 0


def plain_subagents(session_directory, reader, now):
    """The newest plain subagents of a session, oldest first."""
    if session_directory is None:
        return []
    paths = sorted((session_directory / "subagents").glob("agent-*.jsonl"), key=changed_at)
    agents = [subagent(path, reader, now) for path in paths[-AGENTS_PER_SESSION:]]
    return sorted(agents, key=agent_start)

"""A finished run: `<session>/workflows/wf_<id>.json`, with a `workflow_phase` and a `workflow_agent` item per step."""

from hub_for_claude.workflows.reading import shorten
from hub_for_claude.workflows.runs import add_totals

LOG_LINES = 40
STATES = {
    "done": "done",
    "failed": "failed",
    "error": "failed",
    "running": "running",
    "pending": "pending",
    "queued": "pending",
}


def agent_state(value, problems, run_id):
    if value not in STATES:
        problems.add(run_id, f"unknown agent state {value!r}")
        return "pending"
    return STATES[value]


def finished_agent(item, stats, problems, run_id):
    started = item.get("startedAt")
    duration = item.get("durationMs")
    return {
        "index": item.get("index", 0),
        "agentId": item.get("agentId", ""),
        "label": item.get("label", ""),
        "phaseIndex": item.get("phaseIndex", 0),
        "phaseTitle": item.get("phaseTitle", ""),
        "model": item.get("model", ""),
        "state": agent_state(item.get("state"), problems, run_id),
        "queuedAt": item.get("queuedAt"),
        "startedAt": started,
        "endedAt": started + duration if started and duration is not None else None,
        "tokens": item.get("tokens") or 0,
        "toolCalls": item.get("toolCalls") or 0,
        "lastToolName": item.get("lastToolName", ""),
        "lastToolSummary": item.get("lastToolSummary", ""),
        "tools": stats["tools"],
        "usage": stats["usage"],
        "cost": stats["cost"],
        "priced": stats["priced"],
        "promptPreview": item.get("promptPreview", ""),
        "resultPreview": item.get("resultPreview", ""),
        "limit": None,
        "attempt": item.get("attempt") or 1,
    }


def phase_details(document):
    return {
        phase.get("title"): phase.get("detail", "") for phase in document.get("phases") or [] if isinstance(phase, dict)
    }


def finished_run(session_directory, document, reader, problems):
    run_id = document.get("runId", "")
    progress = document.get("workflowProgress")
    if not isinstance(progress, list):
        problems.add(run_id or "a run file", "no workflowProgress list")
        progress = []
    run_directory = session_directory / "subagents" / "workflows" / run_id
    details = phase_details(document)
    phases = [
        {"title": item.get("title", ""), "detail": details.get(item.get("title"), "")}
        for item in progress
        if item.get("type") == "workflow_phase"
    ]
    agents = [
        finished_agent(item, reader.read(run_directory / f"agent-{item.get('agentId', '')}.jsonl"), problems, run_id)
        for item in progress
        if item.get("type") == "workflow_agent"
    ]
    return add_totals(
        {
            "runId": run_id,
            "workflowName": document.get("workflowName") or run_id,
            "summary": document.get("summary", ""),
            "status": document.get("status", "completed"),
            "startTime": document.get("startTime"),
            "durationMs": document.get("durationMs"),
            "phases": phases,
            "agents": agents,
            "logs": [shorten(line, 300) for line in document.get("logs") or []][-LOG_LINES:],
        }
    )

"""A run that is still going: no `wf_<id>.json` yet, so it is built from the script, the journal and the transcripts.

The queue time of an agent is not written anywhere while the run goes, so `queuedAt` stays empty here.
"""

from hub_for_claude.workflows.journal import journal_agents
from hub_for_claude.workflows.reading import preview_of, read_json, read_json_lines
from hub_for_claude.workflows.runs import add_totals, last_tool, phase_index
from hub_for_claude.workflows.scripts import read_script, script_meta


def phase_list(meta_phases, phase_names):
    phases = [dict(phase) for phase in meta_phases]
    known = {phase["title"] for phase in phases}
    for name in phase_names:
        if name and name not in known:
            phases.append({"title": name, "detail": ""})
            known.add(name)
    return phases


def agent_state(entry):
    if not entry["finished"]:
        return "running"
    return "done" if entry["result"] is not None else "failed"


def live_agent(agent_id, entry, stats, meta, phases, index):
    state = agent_state(entry)
    return {
        "index": index,
        "agentId": agent_id,
        "label": entry["label"] or (meta or {}).get("description", ""),
        "phaseIndex": phase_index(phases, entry["phase"]),
        "phaseTitle": entry["phase"],
        "model": (meta or {}).get("model") or stats["model"],
        "state": state,
        "queuedAt": None,
        "startedAt": stats["firstAt"],
        "endedAt": stats["lastAt"] if state != "running" else None,
        "tokens": stats["tokens"],
        "toolCalls": stats["toolCalls"],
        "lastToolName": last_tool(stats["tools"], "name"),
        "lastToolSummary": last_tool(stats["tools"], "summary"),
        "tools": stats["tools"],
        "usage": stats["usage"],
        "cost": stats["cost"],
        "priced": stats["priced"],
        "promptPreview": stats["prompt"],
        "resultPreview": preview_of(entry["result"]),
        "limit": stats["limit"] if state == "running" else None,
        "attempt": entry["attempt"],
    }


def live_run(session_directory, run_id, reader, problems):
    run_directory = session_directory / "subagents" / "workflows" / run_id
    meta = script_meta(read_script(session_directory, run_id))
    if meta is None:
        problems.add(run_id, "no script with a meta block, so phase names come from the journal only")
        meta = {"name": "", "description": "", "phases": []}
    entries = journal_agents(read_json_lines(run_directory / "journal.jsonl"), problems, f"{run_id}/journal.jsonl")
    phases = phase_list(meta["phases"], [entry["phase"] for entry in entries.values()])
    agents = [
        live_agent(
            agent_id,
            entry,
            reader.read(run_directory / f"agent-{agent_id}.jsonl"),
            read_json(run_directory / f"agent-{agent_id}.meta.json"),
            phases,
            index,
        )
        for index, (agent_id, entry) in enumerate(entries.items(), start=1)
    ]
    starts = [agent["startedAt"] for agent in agents if agent["startedAt"]]
    return add_totals(
        {
            "runId": run_id,
            "workflowName": meta["name"] or run_id,
            "summary": meta["description"],
            "status": "running",
            "startTime": min(starts) if starts else None,
            "durationMs": None,
            "phases": phases,
            "agents": agents,
            "logs": [],
        }
    )

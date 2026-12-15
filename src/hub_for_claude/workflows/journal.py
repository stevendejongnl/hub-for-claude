"""The run journal: `{"type": "started", "agentId", "label", "phase"}` and `{"type": "result", "agentId", "result"}`."""

KNOWN_TYPES = {"launched", "started", "result"}


def journal_agents(journal, problems, source="journal.jsonl"):
    """Agents in start order, each with label, phase, whether it finished and its result."""
    agents = {}
    for entry in journal:
        kind = entry.get("type")
        if kind not in KNOWN_TYPES:
            problems.add(source, f"unknown line type {kind!r}")
            continue
        agent_id = entry.get("agentId")
        if kind == "started":
            if not agent_id:
                problems.add(source, "a started line without agentId")
                continue
            agents[agent_id] = {
                "label": entry.get("label") or "",
                "phase": entry.get("phase") or "",
                "finished": False,
                "result": None,
            }
        if kind == "result" and agent_id in agents:
            agents[agent_id].update(finished=True, result=entry.get("result"))
    return agents

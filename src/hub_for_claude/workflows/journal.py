"""The run journal: `started` lines (key, agentId, label, phase) and `result` lines (agentId, result).

A step that is tried again, for example after a usage limit, gets a new `started` line with the same key and a
new agentId. The earlier attempt then never gets a result, so the new attempt takes its place.
"""

KNOWN_TYPES = {"launched", "started", "result"}


def started_agent(entry, attempt):
    return {
        "label": entry.get("label") or "",
        "phase": entry.get("phase") or "",
        "finished": False,
        "result": None,
        "attempt": attempt,
    }


def replace_agent(agents, old_id, new_id, agent):
    """Put the new attempt where the old one was, so the order of the run stays the same."""
    return {new_id if key == old_id else key: agent if key == old_id else value for key, value in agents.items()}


def add_started(agents, keys, entry):
    agent_id, key = entry["agentId"], entry.get("key")
    earlier = keys.get(key) if key else None
    if key:
        keys[key] = agent_id
    if earlier in agents and earlier != agent_id:
        return replace_agent(agents, earlier, agent_id, started_agent(entry, agents[earlier]["attempt"] + 1))
    agents[agent_id] = started_agent(entry, 1)
    return agents


def journal_agents(journal, problems, source="journal.jsonl"):
    """Agents in start order, each with label, phase, attempt, whether it finished and its result."""
    agents, keys = {}, {}
    for entry in journal:
        kind = entry.get("type")
        if kind not in KNOWN_TYPES:
            problems.add(source, f"unknown line type {kind!r}")
            continue
        agent_id = entry.get("agentId")
        if kind == "started" and not agent_id:
            problems.add(source, "a started line without agentId")
            continue
        if kind == "started":
            agents = add_started(agents, keys, entry)
        if kind == "result" and agent_id in agents:
            agents[agent_id].update(finished=True, result=entry.get("result"))
    return agents

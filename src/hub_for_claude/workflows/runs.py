"""The run shape the page reads, shared by live and finished runs."""

FINISHED_STATES = ("done", "failed")


def phase_index(phases, title):
    for index, phase in enumerate(phases, start=1):
        if phase["title"] == title:
            return index
    return 0


def add_totals(run):
    run["totalTokens"] = sum(agent["tokens"] or 0 for agent in run["agents"])
    run["totalToolCalls"] = sum(agent["toolCalls"] or 0 for agent in run["agents"])
    run["totalCost"] = sum(agent.get("cost") or 0.0 for agent in run["agents"])
    run["agentsDone"] = sum(1 for agent in run["agents"] if agent["state"] in FINISHED_STATES)
    return run


def last_tool(tools, field):
    return tools[-1][field] if tools else ""

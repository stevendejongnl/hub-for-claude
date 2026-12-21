"""Running sessions of every account, with their workflow runs, newest first."""

from pathlib import Path

from hub_for_claude.workflows.agents import main_agent, main_transcript, now_milliseconds, plain_subagents
from hub_for_claude.workflows.finished_runs import finished_run
from hub_for_claude.workflows.live_runs import live_run
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.reading import read_json
from hub_for_claude.workflows.transcripts import USAGE_KINDS
from hub_for_claude.workflows.sessions import process_is_alive, running_sessions, session_directory, session_entry

RUNS_PER_SESSION = 12


def run_ids(directory):
    finished = {path.stem for path in (directory / "workflows").glob("wf_*.json")}
    live = {path.name for path in (directory / "subagents" / "workflows").glob("wf_*") if path.is_dir()}
    return sorted(finished), sorted(live - finished)


def run_start(run):
    return run.get("startTime") or 0


def read_finished(directory, run_id, reader, problems):
    document = read_json(directory / "workflows" / f"{run_id}.json")
    if not isinstance(document, dict):
        problems.add(run_id, "the run file is not a JSON object")
        return None
    return finished_run(directory, document, reader, problems)


def session_runs(directory, reader, problems):
    finished, live = run_ids(Path(directory))
    runs = [live_run(directory, run_id, reader, problems) for run_id in live]
    runs += [run for run in (read_finished(directory, run_id, reader, problems) for run_id in finished) if run]
    return sorted(runs, key=run_start, reverse=True)[:RUNS_PER_SESSION]


def session_totals(agents):
    """Usage and estimated price of every agent of a session: main, plain subagents and workflow agents."""
    usage = {kind: sum(agent["usage"][kind] for agent in agents if agent.get("usage")) for kind in USAGE_KINDS}
    return {
        "usage": usage,
        "cost": sum(agent.get("cost") or 0.0 for agent in agents),
        "priced": all(agent.get("priced", True) for agent in agents),
        "toolCalls": sum(agent.get("toolCalls") or 0 for agent in agents),
    }


def session_agents(account_directory, document, directory, reader, now):
    path = main_transcript(account_directory, document["sessionId"])
    main = main_agent(path, document, reader) if path else None
    return main, plain_subagents(directory, reader, now)


def workflow_snapshot(layout, reader, is_alive=process_is_alive, now=now_milliseconds):
    problems = Problems()
    sessions = []
    runs = {}
    moment = now()
    for account, account_directory in layout.account_dirs().items():
        for document in running_sessions(account_directory, is_alive, problems):
            directory = session_directory(account_directory, document["sessionId"])
            found = session_runs(directory, reader, problems) if directory else []
            for run in found:
                run.update(account=account, sessionId=document["sessionId"])
                runs[run["runId"]] = run
            main, agents = session_agents(account_directory, document, directory, reader, moment)
            entry = session_entry(account, document, [run["runId"] for run in found])
            workflow_agents = [agent for run in found for agent in run["agents"]]
            entry.update(
                main=main,
                agents=agents,
                totals=session_totals(([main] if main else []) + agents + workflow_agents),
            )
            sessions.append(entry)
    return {"sessions": sessions, "runs": runs, "problems": problems.as_list(), "now": moment}

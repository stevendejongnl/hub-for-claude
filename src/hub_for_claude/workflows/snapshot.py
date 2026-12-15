"""Running sessions of every account, with their workflow runs, newest first."""

from pathlib import Path

from hub_for_claude.workflows.finished_runs import finished_run
from hub_for_claude.workflows.live_runs import live_run
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.reading import read_json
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


def workflow_snapshot(layout, reader, is_alive=process_is_alive):
    problems = Problems()
    sessions = []
    runs = {}
    for account, account_directory in layout.account_dirs().items():
        for document in running_sessions(account_directory, is_alive, problems):
            directory = session_directory(account_directory, document["sessionId"])
            found = session_runs(directory, reader, problems) if directory else []
            for run in found:
                run.update(account=account, sessionId=document["sessionId"])
                runs[run["runId"]] = run
            sessions.append(session_entry(account, document, [run["runId"] for run in found]))
    return {"sessions": sessions, "runs": runs, "problems": problems.as_list()}

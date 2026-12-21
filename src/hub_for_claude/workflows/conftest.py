import json
import shutil
from pathlib import Path

import pytest

SAMPLES = Path(__file__).parent / "samples"
SESSION_ID = "0beebfbb-0000-4000-8000-000000000001"
LIVE_RUN = "wf_live0001-aaa"
FINISHED_RUN = "wf_c93a2d3e-630"
DONE_AGENT = "ac8d9fd87b7b6ce61"
RUNNING_AGENT = "a444b1519bc3905e6"


def sample(name):
    return SAMPLES / name


def write_session(account_directory, pid=4242, **changes):
    document = json.loads(sample("session.json").read_text())
    document.update(pid=pid, **changes)
    path = Path(account_directory) / "sessions" / f"{pid}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return document


def write_live_run(session_directory, run_id=LIVE_RUN):
    run_directory = session_directory / "subagents" / "workflows" / run_id
    run_directory.mkdir(parents=True, exist_ok=True)
    for name in (
        "journal.jsonl",
        f"agent-{DONE_AGENT}.jsonl",
        f"agent-{DONE_AGENT}.meta.json",
        f"agent-{RUNNING_AGENT}.jsonl",
        f"agent-{RUNNING_AGENT}.meta.json",
    ):
        shutil.copy(sample(name), run_directory / name)
    scripts = session_directory / "workflows" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    shutil.copy(sample("script.js"), scripts / f"shop-audit-{run_id}.js")
    return run_directory


def write_finished_run(session_directory):
    workflows = session_directory / "workflows"
    workflows.mkdir(parents=True, exist_ok=True)
    shutil.copy(sample("finished-run.json"), workflows / f"{FINISHED_RUN}.json")


@pytest.fixture
def session_tree(layout):
    """A running work session in project -home-alex-projects-shop with one live and one finished run."""
    account_directory = layout.account_dir("work")
    write_session(account_directory)
    directory = account_directory / "projects" / "-home-alex-projects-shop" / SESSION_ID
    write_live_run(directory)
    write_finished_run(directory)
    return directory


def write_main_transcript(session_directory):
    """The session's own transcript, next to its folder: `<project>/<session>.jsonl`."""
    path = session_directory.parent / f"{session_directory.name}.jsonl"
    shutil.copy(sample(f"agent-{DONE_AGENT}.jsonl"), path)
    return path


def write_plain_agent(session_directory, agent_id, finished=True, model="claude-haiku-5-5"):
    """A plain subagent from the Agent tool, outside any workflow."""
    subagents = session_directory / "subagents"
    subagents.mkdir(parents=True, exist_ok=True)
    shutil.copy(sample(f"agent-{DONE_AGENT}.jsonl"), subagents / f"agent-{agent_id}.jsonl")
    meta = {"agentType": "Explore", "description": "Find the order code", "requestShape": "background", "model": model}
    if finished is not None:
        meta["finished"] = finished
    (subagents / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return subagents / f"agent-{agent_id}.jsonl"

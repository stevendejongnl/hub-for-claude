import json

from hub_for_claude.workflows.conftest import sample
from hub_for_claude.workflows.finished_runs import finished_run
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.transcripts import TranscriptReader


def real_document():
    return json.loads(sample("finished-run.json").read_text())


def test_reads_phases_agents_and_totals_from_a_real_run_file(tmp_path):
    run = finished_run(tmp_path, real_document(), TranscriptReader(), Problems())
    assert run["workflowName"] == "shop-audit"
    assert run["status"] == "completed"
    assert [phase["title"] for phase in run["phases"]] == ["Build", "Review"]
    assert run["phases"][0]["detail"] == "one designer per part"
    agent = run["agents"][0]
    assert agent["state"] == "done"
    assert agent["queuedAt"] <= agent["startedAt"] < agent["endedAt"]
    assert run["agentsDone"] == 2
    assert run["logs"] == ["confirmed 3, refuted 1"]


def test_reports_an_unknown_agent_state_and_a_missing_progress_list(tmp_path):
    document = real_document()
    document["workflowProgress"][-1]["state"] = "sleeping"
    problems = Problems()
    finished_run(tmp_path, document, TranscriptReader(), problems)
    finished_run(tmp_path, {"runId": "wf_x"}, TranscriptReader(), problems)
    assert problems.as_list() == ["wf_c93a2d3e-630: unknown agent state 'sleeping'", "wf_x: no workflowProgress list"]

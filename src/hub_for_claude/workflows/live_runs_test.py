from hub_for_claude.workflows.conftest import LIVE_RUN, RUNNING_AGENT
from hub_for_claude.workflows.live_runs import live_run, phase_list
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.transcripts import TranscriptReader


def test_builds_a_live_run_from_script_journal_and_transcripts(session_tree):
    run = live_run(session_tree, LIVE_RUN, TranscriptReader(), Problems())
    assert run["workflowName"] == "shop-audit"
    assert run["status"] == "running"
    assert [agent["state"] for agent in run["agents"]] == ["done", "running"]
    running = run["agents"][1]
    assert running["agentId"] == RUNNING_AGENT
    assert running["model"] == "claude-opus-5-5"
    assert running["lastToolName"] == "Bash"
    assert running["endedAt"] is None
    assert run["agentsDone"] == 1
    assert run["totalToolCalls"] == 6


def test_phases_from_the_journal_are_added_after_the_meta_phases(session_tree):
    run = live_run(session_tree, LIVE_RUN, TranscriptReader(), Problems())
    assert [phase["title"] for phase in run["phases"]] == ["Audit", "Verify", "Build"]
    assert run["agents"][0]["phaseIndex"] == 3


def test_reports_a_run_without_a_script(session_tree):
    for path in (session_tree / "workflows" / "scripts").iterdir():
        path.unlink()
    problems = Problems()
    run = live_run(session_tree, LIVE_RUN, TranscriptReader(), problems)
    assert run["workflowName"] == LIVE_RUN
    assert "no script" in problems.as_list()[0]


def test_phase_list_keeps_meta_order_and_drops_duplicates():
    phases = phase_list([{"title": "A", "detail": "x"}], ["B", "A", "B", ""])
    assert phases == [{"title": "A", "detail": "x"}, {"title": "B", "detail": ""}]

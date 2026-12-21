import pytest

from hub_for_claude.workflows.conftest import (
    FINISHED_RUN,
    LIVE_RUN,
    SESSION_ID,
    write_main_transcript,
    write_plain_agent,
    write_session,
)
from hub_for_claude.workflows.snapshot import workflow_snapshot
from hub_for_claude.workflows.transcripts import TranscriptReader


def always_alive(pid):
    return True


def test_lists_running_sessions_with_their_runs(layout, session_tree):
    snapshot = workflow_snapshot(layout, TranscriptReader(), always_alive)
    assert [session["sessionId"] for session in snapshot["sessions"]] == [SESSION_ID]
    assert snapshot["sessions"][0]["runIds"] == [LIVE_RUN, FINISHED_RUN]
    assert snapshot["runs"][LIVE_RUN]["account"] == "work"
    assert snapshot["runs"][FINISHED_RUN]["status"] == "completed"
    assert snapshot["problems"] == []


def test_a_session_whose_process_ended_is_left_out(layout, session_tree):
    assert workflow_snapshot(layout, TranscriptReader(), lambda pid: False)["sessions"] == []


def test_a_running_session_without_runs_is_still_listed(layout):
    write_session(layout.account_dir("personal"), pid=9, sessionId="lonely")
    snapshot = workflow_snapshot(layout, TranscriptReader(), always_alive)
    assert snapshot["sessions"][0]["runIds"] == []
    assert snapshot["sessions"][0]["account"] == "personal"


def test_a_session_lists_its_main_agent_plain_subagents_and_totals(layout, session_tree):
    write_main_transcript(session_tree)
    write_plain_agent(session_tree, "a1")
    snapshot = workflow_snapshot(layout, TranscriptReader(), always_alive, lambda: 0)
    session = snapshot["sessions"][0]
    assert session["main"]["agentId"] == "main"
    assert [agent["agentId"] for agent in session["agents"]] == ["a1"]
    workflow_cost = sum(run["totalCost"] for run in snapshot["runs"].values())
    expected = session["main"]["cost"] + session["agents"][0]["cost"] + workflow_cost
    assert session["totals"]["cost"] == pytest.approx(expected)
    assert session["totals"]["usage"]["output"] > 0
    assert snapshot["now"] == 0


def test_a_session_without_a_transcript_has_no_main_agent(layout):
    write_session(layout.account_dir("personal"), pid=9, sessionId="lonely")
    session = workflow_snapshot(layout, TranscriptReader(), always_alive)["sessions"][0]
    assert session["main"] is None
    assert session["agents"] == []
    assert session["totals"]["cost"] == 0

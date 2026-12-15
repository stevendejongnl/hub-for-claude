from hub_for_claude.workflows.conftest import FINISHED_RUN, LIVE_RUN, SESSION_ID, write_session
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

from hub_for_claude.workflows.agents import RECENT_WRITE_MS, changed_at, main_agent, main_transcript, plain_subagents
from hub_for_claude.workflows.conftest import SESSION_ID, write_main_transcript, write_plain_agent
from hub_for_claude.workflows.transcripts import TranscriptReader


def test_main_transcript_is_found_next_to_the_session_folder(layout, session_tree):
    path = write_main_transcript(session_tree)
    assert main_transcript(layout.account_dir("work"), SESSION_ID) == path


def test_a_session_without_a_transcript_has_no_main(layout):
    assert main_transcript(layout.account_dir("work"), SESSION_ID) is None


def test_the_main_agent_runs_while_the_session_is_busy(session_tree):
    path = write_main_transcript(session_tree)
    main = main_agent(path, {"status": "busy"}, TranscriptReader())
    assert main["state"] == "running"
    assert main["model"] == "claude-opus-5-5"
    assert main["toolCalls"] == 3
    assert main["cost"] > 0
    assert main_agent(path, {"status": "idle"}, TranscriptReader())["state"] == "idle"


def test_a_finished_plain_subagent_is_done_with_its_meta_fields(session_tree):
    path = write_plain_agent(session_tree, "a1")
    [agent] = plain_subagents(session_tree, TranscriptReader(), changed_at(path))
    assert agent["agentId"] == "a1"
    assert agent["label"] == "Find the order code"
    assert agent["agentType"] == "Explore"
    assert agent["model"] == "claude-haiku-5-5"
    assert agent["background"] is True
    assert agent["state"] == "done"
    assert agent["endedAt"] is not None


def test_a_plain_subagent_without_the_finished_flag_runs_while_its_file_changes(session_tree):
    path = write_plain_agent(session_tree, "a2", finished=None, model="inherit")
    written = changed_at(path)
    [agent] = plain_subagents(session_tree, TranscriptReader(), written + 1000)
    assert agent["state"] == "running"
    assert agent["model"] == "claude-opus-5-5"
    [agent] = plain_subagents(session_tree, TranscriptReader(), written + RECENT_WRITE_MS + 1)
    assert agent["state"] == "done"


def test_no_session_folder_gives_no_subagents():
    assert plain_subagents(None, TranscriptReader(), 0) == []

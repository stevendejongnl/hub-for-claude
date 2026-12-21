import json

from hub_for_claude.workflows import activity
from hub_for_claude.workflows.activity_text import TEXT_LIMIT
from hub_for_claude.workflows.activity import ActivityReader, split_heredoc, transcript_path
from hub_for_claude.workflows.conftest import (
    DONE_AGENT,
    LIVE_RUN,
    SESSION_ID,
    sample,
    write_main_transcript,
    write_plain_agent,
)

MOMENT = "2026-12-15T14:00:00.000Z"
LATER = "2026-12-15T14:00:02.000Z"


def call(tool_id, name, arguments, moment=MOMENT):
    content = [{"type": "tool_use", "id": tool_id, "name": name, "input": arguments}]
    return {"type": "assistant", "timestamp": moment, "message": {"role": "assistant", "content": content}}


def result(tool_id, text, tool_result=None, is_error=False, moment=LATER):
    content = [{"type": "tool_result", "tool_use_id": tool_id, "content": text, "is_error": is_error}]
    entry = {"type": "user", "timestamp": moment, "message": {"role": "user", "content": content}}
    if tool_result is not None:
        entry["toolUseResult"] = tool_result
    return entry


def write_transcript(path, entries):
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
    return path


def events_of(path, since=0):
    return ActivityReader().read(path, since)["events"]


def test_an_edit_uses_the_structured_patch_with_line_numbers(tmp_path):
    patch = [
        {
            "oldStart": 19,
            "oldLines": 2,
            "newStart": 19,
            "newLines": 2,
            "lines": ["     def total(self):", "-        return 1", "+        return 2"],
        }
    ]
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [
            call("t1", "Edit", {"file_path": "/repo/basket.py", "old_string": "return 1", "new_string": "return 2"}),
            result("t1", "The file was updated.", {"filePath": "/repo/basket.py", "structuredPatch": patch}),
        ],
    )
    (event,) = events_of(path)
    assert event["kind"] == "edit" and event["path"] == "/repo/basket.py" and event["done"]
    assert event["hunks"] == [{"oldStart": 19, "newStart": 19, "lines": patch[0]["lines"]}]


def test_an_edit_without_a_result_yet_shows_a_diff_of_the_strings(tmp_path):
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [call("t1", "Edit", {"file_path": "/repo/a.py", "old_string": "a = 1\nb = 2", "new_string": "a = 1\nb = 3"})],
    )
    (event,) = events_of(path)
    assert not event["done"]
    assert event["hunks"] == [{"oldStart": None, "newStart": None, "lines": [" a = 1", "-b = 2", "+b = 3"]}]


def test_a_write_keeps_the_content_and_guesses_the_language(tmp_path):
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [call("t1", "Write", {"file_path": "/repo/basket_test.py", "content": "def test_one():\n    pass\n"})],
    )
    (event,) = events_of(path)
    assert event["content"] == "def test_one():\n    pass\n"
    assert event["language"] == "py"


def test_a_read_takes_the_file_content_and_start_line_from_the_result(tmp_path):
    file = {"filePath": "/repo/a.py", "content": "x = 1\ny = 2", "startLine": 40, "numLines": 2, "totalLines": 99}
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [
            call("t1", "Read", {"file_path": "/repo/a.py", "offset": 40}),
            result("t1", "    40\tx = 1\n    41\ty = 2", {"type": "text", "file": file}),
        ],
    )
    (event,) = events_of(path)
    assert event["content"] == "x = 1\ny = 2" and event["startLine"] == 40


def test_a_read_without_a_result_object_strips_the_line_numbers(tmp_path):
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [call("t1", "Read", {"file_path": "/repo/a.py"}), result("t1", "     1\tx = 1\n     2\ty = 2")],
    )
    (event,) = events_of(path)
    assert event["content"] == "x = 1\ny = 2"


def test_a_read_of_an_image_is_marked(tmp_path):
    image = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}]
    path = write_transcript(
        tmp_path / "agent.jsonl", [call("t1", "Read", {"file_path": "/repo/shot.png"}), result("t1", image)]
    )
    (event,) = events_of(path)
    assert event["image"] and event["content"] == ""


def test_a_command_joins_stdout_and_stderr_and_exits_with_zero(tmp_path):
    bash = {"stdout": "4 passed", "stderr": "a warning", "interrupted": False, "isImage": False}
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [call("t1", "Bash", {"command": "uv run pytest -q"}), result("t1", "4 passed", bash)],
    )
    (event,) = events_of(path)
    assert event["kind"] == "command" and event["command"] == "uv run pytest -q"
    assert event["output"] == "4 passed\na warning" and event["exitCode"] == 0


def test_a_failed_command_takes_the_exit_code_from_the_error_text(tmp_path):
    path = write_transcript(
        tmp_path / "agent.jsonl",
        [
            call("t1", "Bash", {"command": "uv run pytest -q"}),
            result("t1", "Exit code 1\n1 failed, 3 passed", "Error: Exit code 1", is_error=True),
        ],
    )
    (event,) = events_of(path)
    assert event["exitCode"] == 1 and event["isError"]
    assert event["output"] == "1 failed, 3 passed"


def test_a_call_without_a_result_is_not_done(tmp_path):
    path = write_transcript(tmp_path / "agent.jsonl", [call("t1", "Bash", {"command": "sleep 60"})])
    (event,) = events_of(path)
    assert not event["done"] and event["output"] == ""


def test_long_texts_are_capped(tmp_path):
    path = write_transcript(
        tmp_path / "agent.jsonl", [call("t1", "Write", {"file_path": "/repo/big.txt", "content": "x" * 30000})]
    )
    (event,) = events_of(path)
    assert len(event["content"]) == TEXT_LIMIT and event["truncated"]


def test_only_the_last_calls_are_kept_and_counted(tmp_path):
    entries = [call(f"t{number}", "Bash", {"command": f"echo {number}"}) for number in range(activity.EVENT_LIMIT + 5)]
    path = write_transcript(tmp_path / "agent.jsonl", entries)
    answer = ActivityReader().read(path)
    assert answer["dropped"] == 5 and answer["total"] == activity.EVENT_LIMIT + 5
    assert answer["events"][0]["command"] == "echo 5" and answer["events"][0]["seq"] == 5


def test_since_returns_calls_from_that_number_on(tmp_path):
    entries = [call("t1", "Bash", {"command": "one"}), call("t2", "Bash", {"command": "two"})]
    path = write_transcript(tmp_path / "agent.jsonl", entries)
    assert [event["command"] for event in events_of(path, since=1)] == ["two"]


def test_a_result_on_a_later_poll_completes_the_call(tmp_path):
    path = write_transcript(tmp_path / "agent.jsonl", [call("t1", "Bash", {"command": "make test"})])
    reader = ActivityReader()
    assert not reader.read(path)["events"][0]["done"]
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(result("t1", "ok", {"stdout": "ok", "stderr": ""})) + "\n")
    (event,) = reader.read(path)["events"]
    assert event["done"] and event["output"] == "ok"


def test_the_sample_transcript_gives_its_three_calls():
    events = events_of(sample(f"agent-{DONE_AGENT}.jsonl"))
    assert [event["kind"] for event in events] == ["read", "search", "command"]


def test_a_heredoc_is_split_into_head_body_and_tail():
    command = "cd /repo && python - <<'EOF'\nprint(1)\nprint(2)\nEOF\necho done"
    assert split_heredoc(command) == {
        "head": "cd /repo && python - <<'EOF'",
        "body": "print(1)\nprint(2)",
        "marker": "EOF",
        "tail": "echo done",
        "language": "python",
    }


def test_a_heredoc_into_a_file_takes_the_language_of_the_file():
    assert split_heredoc('cat > tool.sh <<"END"\necho hi\nEND')["language"] == "sh"


def test_a_command_without_a_closed_heredoc_has_none():
    assert split_heredoc("echo hello") is None
    assert split_heredoc("python - <<EOF\nprint(1)") is None


def test_transcript_path_finds_the_agent_of_a_running_session(layout, session_tree):
    path = transcript_path(layout, "work", SESSION_ID, LIVE_RUN, DONE_AGENT)
    assert path == session_tree / "subagents" / "workflows" / LIVE_RUN / f"agent-{DONE_AGENT}.jsonl"


def test_transcript_path_refuses_unknown_accounts_and_unsafe_ids(layout, session_tree):
    assert transcript_path(layout, "nobody", SESSION_ID, LIVE_RUN, DONE_AGENT) is None
    assert transcript_path(layout, "work", SESSION_ID, "../../etc", DONE_AGENT) is None
    assert transcript_path(layout, "work", SESSION_ID, "not-a-run", DONE_AGENT) is None
    assert transcript_path(layout, "work", "../x", LIVE_RUN, DONE_AGENT) is None


def test_transcript_path_finds_the_main_transcript_and_plain_subagents(layout, session_tree):
    main = write_main_transcript(session_tree)
    plain = write_plain_agent(session_tree, "a1")
    assert transcript_path(layout, "work", SESSION_ID, "main", "main") == main
    assert transcript_path(layout, "work", SESSION_ID, "agents", "a1") == plain

import json

from hub_for_claude.workflows.conftest import DONE_AGENT, sample
from hub_for_claude.workflows.transcripts import TranscriptReader, context_tokens, tool_summary


def test_reads_tools_tokens_prompt_and_times_from_a_real_transcript():
    stats = TranscriptReader().read(sample(f"agent-{DONE_AGENT}.jsonl"))
    assert stats["toolCalls"] == 3
    assert [tool["name"] for tool in stats["tools"]] == ["Read", "Grep", "Bash"]
    assert stats["tools"][0]["summary"] == "/home/alex/projects/shop/app/orders.py"
    assert stats["prompt"].startswith("Audit the orders module")
    assert stats["tokens"] > 0
    assert stats["firstAt"] < stats["lastAt"]


def test_reads_only_lines_added_since_the_last_read(tmp_path):
    path = tmp_path / "agent.jsonl"
    lines = sample(f"agent-{DONE_AGENT}.jsonl").read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:2]))
    reader = TranscriptReader()
    assert reader.read(path)["toolCalls"] == 1
    path.write_text("".join(lines) + lines[1][:20])
    assert reader.read(path)["toolCalls"] == 3


def test_a_shorter_file_is_read_again_from_the_start(tmp_path):
    path = tmp_path / "agent.jsonl"
    lines = sample(f"agent-{DONE_AGENT}.jsonl").read_text().splitlines(keepends=True)
    path.write_text("".join(lines))
    reader = TranscriptReader()
    reader.read(path)
    path.write_text(lines[0])
    assert reader.read(path)["toolCalls"] == 0


def test_a_missing_transcript_gives_empty_numbers(tmp_path):
    assert TranscriptReader().read(tmp_path / "none.jsonl")["toolCalls"] == 0


def test_tool_summary_prefers_the_path_or_command():
    assert tool_summary({"command": "make test", "description": "run tests"}) == "make test"
    assert tool_summary({"other": "value"}) == "value"
    assert tool_summary("not a dict") == ""


def test_context_tokens_add_input_cache_and_output():
    usage = json.loads(
        '{"input_tokens": 2, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 8, "output_tokens": 5}'
    )
    assert context_tokens(usage) == 115

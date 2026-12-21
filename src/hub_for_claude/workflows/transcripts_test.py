import json

import pytest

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


LIMIT_TEXT = "You've hit your 5-hour limit - resets 5:10pm (Europe/Amsterdam)"


def limit_line(moment):
    content = [{"type": "text", "text": LIMIT_TEXT}]
    entry = {"type": "assistant", "timestamp": moment, "isApiErrorMessage": True, "error": "rate_limit"}
    entry["message"] = {"role": "assistant", "content": content, "usage": {"input_tokens": 0, "output_tokens": 0}}
    return json.dumps(entry) + "\n"


def test_a_usage_limit_error_is_kept_and_the_tokens_stay(tmp_path):
    path = tmp_path / "agent.jsonl"
    path.write_text(sample(f"agent-{DONE_AGENT}.jsonl").read_text() + limit_line("2026-12-15T14:04:41.133Z"))
    stats = TranscriptReader().read(path)
    assert stats["limit"]["text"] == LIMIT_TEXT
    assert stats["limit"]["at"] == 1797343481133
    assert stats["tokens"] > 0


def test_a_reply_after_the_limit_clears_it(tmp_path):
    path = tmp_path / "agent.jsonl"
    lines = sample(f"agent-{DONE_AGENT}.jsonl").read_text().splitlines(keepends=True)
    replies = [line for line in lines if json.loads(line)["type"] == "assistant"]
    path.write_text("".join(lines) + limit_line("2026-12-15T14:04:41.133Z"))
    reader = TranscriptReader()
    assert reader.read(path)["limit"] is not None
    path.write_text(path.read_text() + replies[-1])
    assert reader.read(path)["limit"] is None


def reply_line(reply_id, output_tokens, model="claude-opus-5-5"):
    usage = {"input_tokens": 0, "output_tokens": output_tokens}
    message = {"id": reply_id, "model": model, "role": "assistant", "content": [], "usage": usage}
    return json.dumps({"type": "assistant", "timestamp": "2026-12-15T14:04:41.133Z", "message": message}) + "\n"


def test_a_reply_written_as_several_lines_counts_once(tmp_path):
    path = tmp_path / "agent.jsonl"
    path.write_text(reply_line("msg_1", 1_000_000) + reply_line("msg_1", 1_000_000) + reply_line("msg_2", 500_000))
    stats = TranscriptReader().read(path)
    assert stats["usage"]["output"] == 1_500_000
    assert stats["cost"] == pytest.approx(30.0)
    assert stats["model"] == "claude-opus-5-5"
    assert "replies" not in stats


def test_a_repeated_reply_read_in_a_later_poll_replaces_its_numbers(tmp_path):
    path = tmp_path / "agent.jsonl"
    path.write_text(reply_line("msg_1", 100))
    reader = TranscriptReader()
    reader.read(path)
    path.write_text(path.read_text() + reply_line("msg_1", 300))
    assert reader.read(path)["usage"]["output"] == 300


def test_a_model_without_a_price_marks_the_cost_as_incomplete(tmp_path):
    path = tmp_path / "agent.jsonl"
    path.write_text(reply_line("msg_1", 100, model="claude-unknown-9"))
    assert TranscriptReader().read(path)["priced"] is False


def test_the_sample_transcript_has_a_cost():
    stats = TranscriptReader().read(sample(f"agent-{DONE_AGENT}.jsonl"))
    assert stats["usage"]["cacheWrite5m"] > 0
    assert stats["cost"] > 0

"""Agent transcripts (`agent-<id>.jsonl`): start and last time, context tokens, tool calls and the last tools.

The reader also adds up the tokens of every reply by kind, with an estimated API price. Claude Code
writes one reply as several lines with the same message id and the same usage, so each id counts once.

A usage limit shows as an error reply; it holds until the agent replies again.

A transcript grows while its agent works. The reader remembers how far each file was read, so a poll
only parses the lines that were added since.
"""

import threading
from pathlib import Path

from hub_for_claude.workflows.prices import reply_cost, usage_counts
from hub_for_claude.workflows.reading import milliseconds, parse_line, preview_of, shorten

SUMMARY_CHARACTERS = 90
RECENT_TOOLS = 8
SUMMARY_KEYS = ("file_path", "path", "pattern", "command", "url", "query", "skill", "description", "prompt")
TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


USAGE_KINDS = ("input", "cacheRead", "cacheWrite5m", "cacheWrite1h", "output")


def empty_usage():
    return dict.fromkeys(USAGE_KINDS, 0)


def empty_stats():
    return {
        "firstAt": None,
        "lastAt": None,
        "tokens": 0,
        "toolCalls": 0,
        "tools": [],
        "prompt": "",
        "limit": None,
        "model": "",
        "usage": empty_usage(),
        "cost": 0.0,
        "priced": True,
        "replies": {},
    }


def tool_summary(arguments):
    if not isinstance(arguments, dict):
        return ""
    for key in SUMMARY_KEYS:
        if isinstance(arguments.get(key), str) and arguments[key].strip():
            return shorten(arguments[key], SUMMARY_CHARACTERS)
    for value in arguments.values():
        if isinstance(value, str) and value.strip():
            return shorten(value, SUMMARY_CHARACTERS)
    return ""


def context_tokens(usage):
    """Tokens in the context of the latest reply: what the agent holds now, like the run summary shows."""
    return sum(usage.get(key) or 0 for key in TOKEN_KEYS)


def message_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            block.get("text", "") for block in content if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


def add_tool_uses(stats, content, moment):
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            stats["toolCalls"] += 1
            tool = {"name": block.get("name", ""), "summary": tool_summary(block.get("input")), "at": moment}
            stats["tools"] = (stats["tools"] + [tool])[-RECENT_TOOLS:]


def is_limit_error(entry):
    """Claude Code writes a usage limit as an assistant message with isApiErrorMessage and error rate_limit."""
    return entry.get("isApiErrorMessage") is True and entry.get("error") == "rate_limit"


def change_usage(stats, counts, cost, sign):
    for kind in USAGE_KINDS:
        stats["usage"][kind] += sign * counts[kind]
    stats["cost"] += sign * (cost or 0.0)


def add_usage(stats, message):
    """Count a reply once: a later line with the same message id replaces the earlier numbers."""
    counts = usage_counts(message["usage"])
    cost = reply_cost(message.get("model"), message["usage"])
    if cost is None and any(counts.values()):
        stats["priced"] = False
    reply_id = message.get("id")
    if reply_id in stats["replies"]:
        change_usage(stats, *stats["replies"][reply_id], -1)
    if reply_id:
        stats["replies"][reply_id] = (counts, cost)
    change_usage(stats, counts, cost, 1)


def add_assistant(stats, entry, message, moment):
    if is_limit_error(entry):
        stats["limit"] = {"text": shorten(message_text(message.get("content")), SUMMARY_CHARACTERS), "at": moment}
        return
    stats["limit"] = None
    if message.get("model") and message["model"] != "<synthetic>":
        stats["model"] = message["model"]
    if isinstance(message.get("usage"), dict):
        stats["tokens"] = context_tokens(message["usage"])
        add_usage(stats, message)
    add_tool_uses(stats, message.get("content"), moment)


def add_entry(stats, entry):
    moment = milliseconds(entry["timestamp"]) if entry.get("timestamp") else None
    if moment:
        stats["firstAt"] = stats["firstAt"] or moment
        stats["lastAt"] = moment
    message = entry.get("message") if isinstance(entry.get("message"), dict) else {}
    if entry.get("type") == "user" and not stats["prompt"]:
        stats["prompt"] = preview_of(message_text(message.get("content")))
    if entry.get("type") == "assistant":
        add_assistant(stats, entry, message, moment)


def read_from(path, offset, stats):
    """Parse whole lines from offset on and return where the last whole line ends."""
    with path.open("rb") as handle:
        handle.seek(offset)
        chunk = handle.read()
    end = chunk.rfind(b"\n") + 1
    for line in chunk[:end].decode("utf-8", errors="replace").splitlines():
        entry = parse_line(line)
        if entry is not None:
            add_entry(stats, entry)
    return offset + end


def copy_stats(stats):
    copy = {key: value for key, value in stats.items() if key != "replies"}
    return dict(copy, tools=list(stats["tools"]), usage=dict(stats["usage"]))


class TranscriptReader:
    def __init__(self):
        self.lock = threading.Lock()
        self.cache = {}

    def read(self, path):
        with self.lock:
            return copy_stats(self.read_new_lines(Path(path)))

    def read_new_lines(self, path):
        try:
            size = path.stat().st_size
        except OSError:
            return empty_stats()
        offset, stats = self.cache.get(path, (0, empty_stats()))
        if size < offset:
            offset, stats = 0, empty_stats()
        if size != offset:
            offset = read_from(path, offset, stats)
            self.cache[path] = (offset, stats)
        return stats

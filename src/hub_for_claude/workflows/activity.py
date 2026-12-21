"""The tool calls of one agent with their full input and result, for the IDE view.

The snapshot keeps a short summary per tool call. This module keeps the whole call: the patch of an
Edit, the content of a Write or Read, and the command, output and exit code of a Bash call. A result
comes on a later line than its call; the two are paired on `tool_use_id`.

The page asks for one agent at a time, so these large texts never travel with the snapshot poll.
Each text is capped at TEXT_LIMIT characters and only the last EVENT_LIMIT calls are kept. Every call
has a sequence number, so the page can ask only for the calls from a number on.
"""

import difflib
import re
import threading
from pathlib import Path

from hub_for_claude.workflows.activity_text import HEREDOC_START, cap, language_of
from hub_for_claude.workflows.reading import milliseconds, parse_line
from hub_for_claude.workflows.agents import main_transcript
from hub_for_claude.workflows.sessions import session_directory
from hub_for_claude.workflows.shell_edits import file_changes, heredoc_target
from hub_for_claude.workflows.transcripts import tool_summary

SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
EVENT_LIMIT = 200
EDIT_TOOLS = ("Edit", "MultiEdit")
COMMAND_TOOLS = ("Bash", "bash")
SEARCH_TOOLS = ("Grep", "Glob")
EXIT_CODE = re.compile(r"^Exit code (-?\d+)\s*\n?")
NUMBERED_LINE = re.compile(r"^\s*\d+\t")


def result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            block.get("text", "") for block in content if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


def heredoc_language(head):
    """`cat > tool.py <<EOF` names its file; `python - <<EOF` names its program."""
    target = re.search(r">\s*(\S+)", head.split("<<")[0])
    if target and Path(target.group(1)).suffix:
        return Path(target.group(1)).suffix.lstrip(".").lower()
    return language_of(head.split("<<")[0])


def split_heredoc(command):
    """The first heredoc of a command: the line that starts it, its body, and what follows the end marker."""
    lines = command.split("\n")
    for index, line in enumerate(lines):
        found = HEREDOC_START.search(line)
        if not found:
            continue
        marker = found.group(2)
        for end in range(index + 1, len(lines)):
            if lines[end].strip() == marker:
                return {
                    "head": "\n".join(lines[: index + 1]),
                    "body": "\n".join(lines[index + 1 : end]),
                    "marker": marker,
                    "tail": "\n".join(lines[end + 1 :]),
                    "language": heredoc_language(line),
                }
        return None
    return None


def hunks_from_strings(old, new):
    """For an Edit without a structuredPatch: a diff of the two strings, without line numbers in the file."""
    old_lines = old.split("\n") if old else []
    new_lines = new.split("\n") if new else []
    lines = [line for line in difflib.ndiff(old_lines, new_lines) if not line.startswith("? ")]
    return [{"oldStart": None, "newStart": None, "lines": [line[0] + line[2:] for line in lines]}]


def hunks_from_patch(patch):
    hunks = []
    for hunk in patch if isinstance(patch, list) else []:
        if isinstance(hunk, dict) and isinstance(hunk.get("lines"), list):
            hunks.append(
                {
                    "oldStart": hunk.get("oldStart"),
                    "newStart": hunk.get("newStart"),
                    "lines": [str(line) for line in hunk["lines"]],
                }
            )
    return hunks


def edit_pairs(arguments):
    if isinstance(arguments.get("edits"), list):
        return [edit for edit in arguments["edits"] if isinstance(edit, dict)]
    return [arguments]


def edit_event(arguments):
    hunks = []
    for edit in edit_pairs(arguments):
        hunks += hunks_from_strings(str(edit.get("old_string", "")), str(edit.get("new_string", "")))
    return {"kind": "edit", "path": str(arguments.get("file_path", "")), "hunks": hunks}


def write_event(arguments):
    content, truncated = cap(arguments.get("content"))
    path = str(arguments.get("file_path", ""))
    return {"kind": "write", "path": path, "content": content, "truncated": truncated, "language": language_of(path)}


def read_event(arguments):
    path = str(arguments.get("file_path", ""))
    start = arguments.get("offset") if isinstance(arguments.get("offset"), int) else 1
    return {"kind": "read", "path": path, "startLine": max(start, 1), "content": "", "language": language_of(path)}


def command_heredoc(command):
    """The first heredoc, with the file it writes when it is `cat > file <<EOF`: the page then shows no scratch file."""
    heredoc = split_heredoc(command)
    if heredoc is not None:
        target = heredoc_target(heredoc["head"].split("\n")[-1])
        heredoc["target"] = target[0] if target else ""
    return heredoc


def command_event(arguments):
    command, truncated = cap(arguments.get("command"))
    return {
        "kind": "command",
        "command": command,
        "truncated": truncated,
        "heredoc": command_heredoc(command),
        "changes": file_changes(command),
        "background": bool(arguments.get("run_in_background")),
        "description": str(arguments.get("description", "")),
    }


def search_event(arguments):
    return {"kind": "search", "pattern": str(arguments.get("pattern", "")), "path": str(arguments.get("path", ""))}


def event_body(name, arguments):
    arguments = arguments if isinstance(arguments, dict) else {}
    if name in EDIT_TOOLS:
        return edit_event(arguments)
    if name == "Write":
        return write_event(arguments)
    if name == "Read":
        return read_event(arguments)
    if name in COMMAND_TOOLS:
        return command_event(arguments)
    if name in SEARCH_TOOLS:
        return search_event(arguments)
    return {"kind": "other"}


def new_event(block, moment, sequence):
    name = str(block.get("name", ""))
    event = {
        "id": str(block.get("id", "")),
        "seq": sequence,
        "tool": name,
        "summary": tool_summary(block.get("input")),
        "at": moment,
        "doneAt": None,
        "done": False,
        "isError": False,
        "output": "",
        "outputTruncated": False,
    }
    event.update(event_body(name, block.get("input")))
    return event


def has_image(content):
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "image" for block in content
    )


def read_content(result, event):
    """A Read result as plain file lines: from toolUseResult.file, or from the text with its line numbers taken off."""
    if isinstance(result, dict) and isinstance(result.get("file"), dict):
        file = result["file"]
        if isinstance(file.get("startLine"), int):
            event["startLine"] = file["startLine"]
        return file.get("content", "")
    lines = event["output"].split("\n")
    if lines and all(NUMBERED_LINE.match(line) for line in lines if line):
        return "\n".join(NUMBERED_LINE.sub("", line, count=1) for line in lines)
    return ""


def apply_command_result(event, result, text):
    found = EXIT_CODE.match(text)
    if isinstance(result, dict) and ("stdout" in result or "stderr" in result):
        output = "\n".join(part for part in (str(result.get("stdout") or ""), str(result.get("stderr") or "")) if part)
        event["interrupted"] = bool(result.get("interrupted"))
        event["backgroundTaskId"] = result.get("backgroundTaskId")
    else:
        output = text[found.end() :] if found else text
    event["output"], event["outputTruncated"] = cap(output)
    event["exitCode"] = int(found.group(1)) if found else (1 if event["isError"] else 0)


def apply_edit_result(event, result):
    if isinstance(result, dict) and result.get("structuredPatch"):
        event["hunks"] = hunks_from_patch(result["structuredPatch"])


def apply_result(event, block, result, moment):
    text = result_text(block.get("content"))
    event["done"] = True
    event["doneAt"] = moment
    event["isError"] = block.get("is_error") is True
    if event["kind"] == "command":
        apply_command_result(event, result, text)
        return
    event["output"], event["outputTruncated"] = cap(text)
    if event["kind"] == "read":
        event["image"] = has_image(block.get("content"))
        event["content"], event["truncated"] = cap(read_content(result, event))
    if event["kind"] == "edit":
        apply_edit_result(event, result)


def empty_activity():
    return {"events": [], "byId": {}, "dropped": 0}


def drop_oldest(activity):
    while len(activity["events"]) > EVENT_LIMIT:
        old = activity["events"].pop(0)
        activity["byId"].pop(old["id"], None)
        activity["dropped"] += 1


def add_entry(activity, entry):
    moment = milliseconds(entry["timestamp"]) if entry.get("timestamp") else None
    message = entry.get("message") if isinstance(entry.get("message"), dict) else {}
    content = message.get("content")
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if entry.get("type") == "assistant" and block.get("type") == "tool_use":
            event = new_event(block, moment, activity["dropped"] + len(activity["events"]))
            activity["events"].append(event)
            activity["byId"][event["id"]] = event
            drop_oldest(activity)
        elif entry.get("type") == "user" and block.get("type") == "tool_result":
            event = activity["byId"].get(block.get("tool_use_id"))
            if event is not None:
                apply_result(event, block, entry.get("toolUseResult"), moment)


def read_from(path, offset, activity):
    with path.open("rb") as handle:
        handle.seek(offset)
        chunk = handle.read()
    end = chunk.rfind(b"\n") + 1
    for line in chunk[:end].decode("utf-8", errors="replace").splitlines():
        entry = parse_line(line)
        if entry is not None:
            add_entry(activity, entry)
    return offset + end


def as_response(activity, since):
    """Events from number `since` on. The page asks again from its first call that had no result yet."""
    events = [dict(event) for event in activity["events"] if event["seq"] >= since]
    return {"events": events, "dropped": activity["dropped"], "total": activity["dropped"] + len(activity["events"])}


class ActivityReader:
    """Like TranscriptReader: remembers how far each transcript was read, so a poll parses only new lines."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cache = {}

    def read(self, path, since=0):
        with self.lock:
            return as_response(self.read_new_lines(Path(path)), since)

    def read_new_lines(self, path):
        try:
            size = path.stat().st_size
        except OSError:
            return empty_activity()
        offset, activity = self.cache.get(path, (0, empty_activity()))
        if size < offset:
            offset, activity = 0, empty_activity()
        if size != offset:
            offset = read_from(path, offset, activity)
            self.cache[path] = (offset, activity)
        return activity


MAIN_RUN = "main"
PLAIN_AGENTS_RUN = "agents"


def transcript_path(layout, account, session_id, run_id, agent_id):
    """The transcript of one agent, or None. Every part must be a plain id, so no path leaves the account.

    Run `main` is the session's own transcript, run `agents` holds the plain subagents and a `wf_` run
    holds the agents of that workflow.
    """
    accounts = layout.account_dirs()
    if account not in accounts or not all(SAFE_ID.match(str(part)) for part in (session_id, run_id, agent_id)):
        return None
    if run_id == MAIN_RUN:
        return main_transcript(accounts[account], session_id)
    if run_id != PLAIN_AGENTS_RUN and not run_id.startswith("wf_"):
        return None
    directory = session_directory(accounts[account], session_id)
    if directory is None:
        return None
    if run_id == PLAIN_AGENTS_RUN:
        return directory / "subagents" / f"agent-{agent_id}.jsonl"
    return directory / "subagents" / "workflows" / run_id / f"agent-{agent_id}.jsonl"

import json

from hub_for_claude.usage import UsageIndex, scan_file


def tool_event(day, name, arguments):
    block = {"type": "tool_use", "name": name, "input": arguments}
    return {"timestamp": day, "message": {"content": [block]}}


def write_transcript(layout, account, slug, events):
    directory = layout.account_dir(account) / "projects" / slug
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "session.jsonl"
    path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
    return path


def scanned(layout, cache=None, reader=scan_file):
    index = UsageIndex(layout, cache, reader)
    index.scan()
    return index.snapshot()["usage"]


def test_counts_skills_servers_agents_and_commands(layout):
    write_transcript(
        layout,
        "work",
        "-home-a",
        [
            tool_event("2026-11-01T10:00:00.000Z", "Skill", {"skill": "gitea"}),
            tool_event("2026-11-03T10:00:00.000Z", "Skill", {"skill": "gitea"}),
            tool_event("2026-11-02T10:00:00.000Z", "mcp__trydent__tryton_search", {}),
            tool_event("2026-11-02T11:00:00.000Z", "Agent", {"subagent_type": "Explore"}),
            tool_event("2026-11-02T12:00:00.000Z", "Bash", {"command": "ls"}),
            {"timestamp": "2026-11-04T09:00:00.000Z", "message": {"content": "<command-name>/jira</command-name>"}},
        ],
    )
    usage = scanned(layout)
    assert usage["skill:gitea"]["count"] == 2
    assert usage["skill:gitea"]["last"] == "2026-11-03T10:00:00.000Z"
    assert usage["skill:gitea"]["first"] == "2026-11-01"
    assert usage["mcp:trydent"]["top_tools"] == [{"name": "tryton_search", "count": 1}]
    assert usage["agent:Explore"]["count"] == 1
    assert usage["command:jira"]["count"] == 1
    assert usage["skill:jira"]["count"] == 1
    assert "Bash" not in json.dumps(usage)


def test_counts_projects_and_accounts(layout):
    write_transcript(layout, "work", "-home-a", [tool_event("2026-11-01T10:00:00.000Z", "Skill", {"skill": "x"})])
    write_transcript(layout, "personal", "-home-b", [tool_event("2026-11-02T10:00:00.000Z", "Skill", {"skill": "x"})])
    entry = scanned(layout)["skill:x"]
    assert entry["projects"] == 2
    assert entry["accounts"] == ["personal", "work"]


def test_cache_skips_unchanged_files(layout, tmp_path):
    write_transcript(layout, "work", "-home-a", [tool_event("2026-11-01T10:00:00.000Z", "Skill", {"skill": "x"})])
    cache = tmp_path / "cache" / "usage.json"
    scanned(layout, cache)
    calls = []
    assert scanned(layout, cache, lambda path: calls.append(path) or {})["skill:x"]["count"] == 1
    assert calls == []


def test_usage_endpoint_reports_when_ready(layout, tmp_path):
    from starlette.testclient import TestClient

    from hub_for_claude.server import create_app

    write_transcript(layout, "work", "-home-a", [tool_event("2026-11-01T10:00:00.000Z", "Skill", {"skill": "x"})])
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}))
    client.get("/api/usage")
    client.app.state.usage.thread.join()
    body = client.get("/api/usage").json()
    assert body["ready"] is True
    assert body["usage"]["skill:x"]["count"] == 1


def test_counts_direct_script_runs_but_not_reading_them(layout):
    folder = "/home/a/.claude/accounts/work/skills/gcal"
    write_transcript(
        layout,
        "work",
        "-home-a",
        [
            tool_event("2026-11-01T10:00:00.000Z", "Bash", {"command": f"python3 {folder}/scripts/list.py --today"}),
            tool_event("2026-11-01T11:00:00.000Z", "Bash", {"command": f"cd /tmp && {folder}/run.sh"}),
            tool_event("2026-11-01T12:00:00.000Z", "Bash", {"command": f"cat {folder}/run.sh"}),
            tool_event("2026-11-01T13:00:00.000Z", "Bash", {"command": f"ls {folder}/scripts/list.py"}),
        ],
    )
    assert scanned(layout)["script:gcal"]["count"] == 2


def test_built_in_commands_are_not_skills(layout):
    write_transcript(
        layout,
        "work",
        "-home-a",
        [
            {"timestamp": "2026-11-04T09:00:00.000Z", "message": {"content": "<command-name>/exit</command-name>"}},
        ],
    )
    usage = scanned(layout)
    assert usage["command:exit"]["count"] == 1
    assert "skill:exit" not in usage

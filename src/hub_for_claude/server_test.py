import os
import re
import pytest
from starlette.testclient import TestClient

from hub_for_claude.external import Desktop
from hub_for_claude.server import create_app
from hub_for_claude.sync import points_into_bank, sync_all
from hub_for_claude.conftest import make_note

SLUG = "-home-test"
HEADERS = {"X-Requested-With": "hub-for-claude"}


@pytest.fixture
def client(layout, tmp_path):
    app = create_app(layout, tmp_path / "trash", {"testserver"})
    return TestClient(app)


def query(account, filename):
    return {"account": account, "slug": SLUG, "filename": filename}


def test_list_shows_local_notes_once_and_shared_notes_as_shared(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    write_note("work", SLUG, "feedback_s.md", make_note("s", scope="shared"))
    sync_all(layout)
    notes = client.get("/api/notes").json()
    accounts = sorted((item["filename"], item["account"]) for item in notes)
    assert accounts == [("feedback_a.md", "work"), ("feedback_s.md", "shared")]


def test_read_note_returns_rendered_html_and_resolves_links(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    text = make_note("b").replace("Body of b.", "See [[a]] and [[ghost]].")
    write_note("work", SLUG, "feedback_b.md", text)
    note = client.get("/api/note", params=query("work", "feedback_b.md")).json()
    assert 'data-filename="feedback_a.md"' in note["html"]
    assert 'class="note-link missing"' in note["html"]


def test_hostile_markdown_is_neutralised(client, layout, write_note):
    hostile = make_note("x").replace(
        "Body of x.", "<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>\n\n[go](javascript:alert(1))"
    )
    write_note("work", SLUG, "feedback_x.md", hostile)
    html = client.get("/api/note", params=query("work", "feedback_x.md")).json()["html"]
    assert "<script" not in html
    assert "<img" not in html
    assert "javascript:" not in html


def test_save_updates_file_and_detects_stale_edit(client, layout, write_note):
    path = write_note("work", SLUG, "feedback_a.md", make_note("a"))
    note = client.get("/api/note", params=query("work", "feedback_a.md")).json()
    edited = note["raw"].replace("Body of a.", "Edited.")
    body = {**query("work", "feedback_a.md"), "raw": edited, "modified_ns": note["modified_ns"]}
    assert client.put("/api/note", json=body, headers=HEADERS).status_code == 200
    assert "Edited." in path.read_text()
    stale = client.put("/api/note", json=body, headers=HEADERS)
    assert stale.status_code == 409


def test_save_rejects_broken_front_matter(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    note = client.get("/api/note", params=query("work", "feedback_a.md")).json()
    body = {**query("work", "feedback_a.md"), "raw": "no front matter", "modified_ns": note["modified_ns"]}
    assert client.put("/api/note", json=body, headers=HEADERS).status_code == 400


def test_writes_need_the_custom_header(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    response = client.post("/api/share", json=query("work", "feedback_a.md"))
    assert response.status_code == 403


def test_unknown_host_is_refused(client):
    assert client.get("/api/notes", headers={"Host": "evil.example"}).status_code == 403


def test_security_headers_are_set(client):
    response = client.get("/api/accounts")
    assert "script-src 'self'" in response.headers["content-security-policy"]


def test_share_then_unshare_over_http(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    assert client.post("/api/share", json=query("work", "feedback_a.md"), headers=HEADERS).status_code == 200
    assert points_into_bank(layout, layout.memory_dir("personal", SLUG) / "feedback_a.md")
    body = {"slug": SLUG, "filename": "feedback_a.md", "keep_account": "work"}
    assert client.post("/api/unshare", json=body, headers=HEADERS).status_code == 200
    assert not (layout.memory_dir("personal", SLUG) / "feedback_a.md").exists()


def test_path_traversal_is_rejected(client):
    response = client.get("/api/note", params={"account": "work", "slug": "..", "filename": "x.md"})
    assert response.status_code == 404


def test_delete_needs_confirmation_and_moves_to_trash(client, layout, write_note, tmp_path):
    path = write_note("work", SLUG, "feedback_a.md", make_note("a"))
    refused = client.post("/api/delete", json=query("work", "feedback_a.md"), headers=HEADERS)
    assert refused.status_code == 400
    assert path.exists()
    body = {**query("work", "feedback_a.md"), "confirm": True}
    assert client.post("/api/delete", json=body, headers=HEADERS).status_code == 200
    assert not path.exists()
    assert list((tmp_path / "trash").rglob("feedback_a.md"))


def test_health_flags_work_terms_in_shared_notes(client, layout, write_note):
    terms = layout.config_directory
    terms.mkdir(parents=True)
    (terms / "work-terms.txt").write_text("# my terms\nacme\n\\bORD-\\d+\n", encoding="utf-8")
    text = make_note("s", scope="shared").replace("Body of s.", "About Acme and ORD-12.")
    write_note("work", SLUG, "feedback_s.md", text)
    sync_all(layout)
    kinds = [item["kind"] for item in client.get("/api/health").json()]
    assert "work-terms" in kinds


def test_health_flags_near_duplicates_across_accounts(client, layout, write_note):
    write_note("work", SLUG, "feedback_no_bak_files.md", make_note("one"))
    write_note("personal", SLUG, "feedback_no_backup_files.md", make_note("two"))
    kinds = [item["kind"] for item in client.get("/api/health").json()]
    assert "near-duplicate" in kinds


def test_health_flags_unindexed_and_dangling(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    (layout.memory_dir("work", SLUG) / "MEMORY.md").write_text("- [gone](missing.md) - x\n")
    (layout.memory_dir("work", SLUG) / "broken.md").symlink_to(layout.bank_root / "nowhere.md")
    kinds = {item["kind"] for item in client.get("/api/health").json()}
    assert {"not-indexed", "index-without-file", "dangling-link"} <= kinds


def test_health_accepts_dot_slash_index_links(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    (layout.memory_dir("work", SLUG) / "MEMORY.md").write_text("- [a](./feedback_a.md) - x\n")
    kinds = {item["kind"] for item in client.get("/api/health").json()}
    assert "index-without-file" not in kinds
    assert "not-indexed" not in kinds


def test_health_does_not_flag_unrelated_notes_sharing_a_prefix(client, layout, write_note):
    write_note("work", SLUG, "feedback_no_emoji_in_files.md", make_note("one"))
    write_note("personal", SLUG, "feedback_no_system_files.md", make_note("two"))
    kinds = {item["kind"] for item in client.get("/api/health").json()}
    assert "near-duplicate" not in kinds


def test_is_idle_only_after_the_limit():
    from hub_for_claude.command_line import is_idle

    assert not is_idle(100.0, 150.0, 60)
    assert is_idle(100.0, 161.0, 60)
    assert not is_idle(100.0, 9999.0, 0)


def test_requests_refresh_the_idle_clock(client):
    before = client.app.state.last_request
    client.get("/api/accounts")
    assert client.app.state.last_request >= before


def test_list_directly_after_a_paragraph_line_renders_as_a_list():
    from hub_for_claude.catalog import render_body

    rendered = render_body("**How to apply:**\n- first\n- second\n", {})
    assert "<li>first</li>" in rendered


def test_list_like_lines_inside_a_code_fence_stay_code():
    from hub_for_claude.catalog import render_body

    rendered = render_body("text\n```\nline\n- not a list\n```\n", {})
    assert "<li>" not in rendered


def test_front_matter_with_a_yaml_timestamp_is_json_safe():
    import datetime

    from hub_for_claude.catalog import json_safe

    value = {"metadata": {"modified": datetime.datetime(2026, 7, 22, 18, 22)}}
    assert json_safe(value)["metadata"]["modified"] == "2026-07-22 18:22:00"


def test_cleanup_flags_missing_project_folder_and_dead_path(client, write_note):
    text = make_note("a").replace("Body of a.", "See `/mnt/nonexistent-dir-xyz/file`.")
    write_note("work", "-nonexistent-project-xyz", "feedback_a.md", text)
    found = client.get("/api/cleanup").json()
    kinds = {reason["kind"] for reason in found[0]["reasons"]}
    assert kinds == {"folder-missing", "dead-path"}


def test_cleanup_ignores_paths_in_notes_that_describe_a_removal(client, write_note):
    text = make_note("a").replace("Body of a.", "Removed `/mnt/nonexistent-dir-xyz/file`.")
    write_note("work", "-home", "feedback_a.md", text)
    found = client.get("/api/cleanup").json()
    assert all(reason["kind"] != "dead-path" for item in found for reason in item["reasons"])


def test_merge_appends_body_and_trashes_the_folded_note(client, layout, write_note, tmp_path):
    keep = write_note("work", SLUG, "feedback_a.md", make_note("a"))
    fold = write_note("work", SLUG, "feedback_b.md", make_note("b"))
    body = {"keep": query("work", "feedback_a.md"), "fold": query("work", "feedback_b.md")}
    assert client.post("/api/merge", json=body, headers=HEADERS).status_code == 200
    assert "## Merged from b" in keep.read_text()
    assert "Body of b." in keep.read_text()
    assert not fold.exists()
    assert list((tmp_path / "trash").rglob("feedback_b.md"))


def test_merge_refuses_the_same_note_twice(client, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    both = query("work", "feedback_a.md")
    response = client.post("/api/merge", json={"keep": both, "fold": both}, headers=HEADERS)
    assert response.status_code == 400


def test_launcher_script_is_served(client):
    response = client.get("/static/palette.js")
    assert response.status_code == 200
    assert "paletteOpen" in response.text


def test_delete_removes_the_index_line(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    write_note("work", SLUG, "feedback_b.md", make_note("b"))
    index = layout.memory_dir("work", SLUG) / "MEMORY.md"
    index.write_text("- [a](feedback_a.md) - first\n- [b](feedback_b.md) - second\n", encoding="utf-8")
    body = {**query("work", "feedback_a.md"), "confirm": True}
    assert client.post("/api/delete", json=body, headers=HEADERS).status_code == 200
    assert index.read_text(encoding="utf-8") == "- [b](feedback_b.md) - second\n"


def test_fix_index_removes_only_dead_lines(client, layout, write_note):
    write_note("work", SLUG, "feedback_b.md", make_note("b"))
    index = layout.memory_dir("work", SLUG) / "MEMORY.md"
    index.write_text("- [gone](feedback_gone.md) - x\n- [b](feedback_b.md) - second\n", encoding="utf-8")
    done = client.post("/api/health/fix-index", json={}, headers=HEADERS)
    assert done.json() == {"removed": 1}
    assert index.read_text(encoding="utf-8") == "- [b](feedback_b.md) - second\n"


def test_fix_index_handles_dot_slash_links(client, layout, write_note):
    write_note("work", SLUG, "feedback_b.md", make_note("b"))
    index = layout.memory_dir("work", SLUG) / "MEMORY.md"
    index.write_text("- [gone](./feedback_gone.md) - x\n- [b](./feedback_b.md) - second\n", encoding="utf-8")
    assert client.post("/api/health/fix-index", json={}, headers=HEADERS).json() == {"removed": 1}
    assert index.read_text(encoding="utf-8") == "- [b](./feedback_b.md) - second\n"


def test_open_url_only_allows_project_links(layout, tmp_path):
    opened = []
    desktop = Desktop(open_page=lambda url: opened.append(url) or True)
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}, desktop=desktop))
    headers = {"X-Requested-With": "hub-for-claude"}
    url = "https://github.com/stevendejongnl/hub-for-claude/issues"
    good = client.post("/api/open-url", json={"url": url}, headers=headers)
    bad = client.post("/api/open-url", json={"url": "https://example.com/"}, headers=headers)
    assert good.status_code == 200 and bad.status_code == 400
    assert opened == [url]


def test_revision_follows_the_files_and_drops_the_cached_scan(client, layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    first = client.get("/api/revision").json()["revision"]
    client.get("/api/projects")
    assert client.get("/api/revision").json()["revision"] == first
    assert client.app.state.scan_cache is not None
    write_note("work", SLUG, "feedback_b.md", make_note("b"))
    assert client.get("/api/revision").json()["revision"] != first
    assert client.app.state.scan_cache is None


def test_every_script_and_style_of_the_page_is_served(client):
    page = client.get("/").text
    assets = re.findall(r'(?:src|href)="(/static/[^"]+)"', page)
    assert "/static/loading.js" in assets and "/static/loading.css" in assets
    assert all(client.get(asset).status_code == 200 for asset in assets)


def test_workflows_lists_running_sessions_and_their_runs(client, layout):
    from hub_for_claude.workflows.conftest import write_session

    write_session(layout.account_dir("work"), pid=os.getpid(), sessionId="alive")
    write_session(layout.account_dir("work"), pid=999999999, sessionId="ended")
    snapshot = client.get("/api/workflows").json()
    assert [session["sessionId"] for session in snapshot["sessions"]] == ["alive"]
    assert snapshot["runs"] == {} and snapshot["problems"] == []


def test_workflow_activity_returns_the_tool_calls_of_one_agent(client, layout):
    from hub_for_claude.workflows.conftest import DONE_AGENT, LIVE_RUN, SESSION_ID, write_live_run, write_session

    write_session(layout.account_dir("work"), pid=os.getpid())
    directory = layout.account_dir("work") / "projects" / "-home-alex-projects-shop" / SESSION_ID
    write_live_run(directory)
    query = {"account": "work", "session": SESSION_ID, "run": LIVE_RUN, "agent": DONE_AGENT}
    answer = client.get("/api/workflows/activity", params=query).json()
    assert [event["tool"] for event in answer["events"]] == ["Read", "Grep", "Bash"]
    assert client.get("/api/workflows/activity", params={**query, "since": "2"}).json()["events"][0]["tool"] == "Bash"


def test_workflow_activity_refuses_a_path_outside_the_run(client):
    query = {"account": "work", "session": "x", "run": "../../secrets", "agent": "a"}
    assert client.get("/api/workflows/activity", params=query).status_code == 404


def test_workflow_changes_lists_the_edits_in_the_folder_of_a_session(client, layout, tmp_path):
    import subprocess

    from hub_for_claude.workflows.conftest import write_session

    folder = tmp_path / "shop"
    folder.mkdir()
    (folder / "a.txt").write_text("a\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    write_session(layout.account_dir("work"), pid=os.getpid(), sessionId="alive", cwd=str(folder))
    answer = client.get("/api/workflows/changes", params={"account": "work", "session": "alive"}).json()
    assert answer["repository"] is True
    assert [entry["path"] for entry in answer["files"]] == ["a.txt"]


def test_workflow_changes_never_takes_a_folder_from_the_request(client, layout, tmp_path):
    from hub_for_claude.workflows.conftest import write_session

    write_session(layout.account_dir("work"), pid=os.getpid(), sessionId="alive", cwd=str(tmp_path))
    query = {"account": "work", "session": "alive", "cwd": "/etc"}
    assert client.get("/api/workflows/changes", params=query).json()["repository"] is False
    assert client.get("/api/workflows/changes", params={"account": "work", "session": "gone"}).status_code == 404
    assert client.get("/api/workflows/changes", params={"account": "nobody", "session": "alive"}).status_code == 404


def test_workflow_terminal_is_available_only_for_a_session_in_a_tmux_pane(client, layout):
    from hub_for_claude.workflows.conftest import write_session
    from hub_for_claude.workflows.session_terminal_test import Machine

    write_session(layout.account_dir("work"), pid=os.getpid(), sessionId="alive")
    query = {"account": "work", "session": "alive"}
    client.app.state.terminal_run = Machine({os.getpid(): 300}, {300: "%4"}).run
    assert client.get("/api/workflows/terminal", params=query).json() == {"available": True, "terminal": "tmux"}
    client.app.state.terminal_run = Machine({os.getpid(): 1}, {300: "%4"}).run
    assert client.get("/api/workflows/terminal", params=query).json() == {"available": False, "terminal": None}
    assert client.get("/api/workflows/terminal", params={**query, "session": "gone"}).status_code == 404


def test_workflow_terminal_post_brings_the_pane_forward(client, layout):
    from hub_for_claude.workflows.conftest import write_session
    from hub_for_claude.workflows.session_terminal_test import Machine

    write_session(layout.account_dir("work"), pid=os.getpid(), sessionId="alive")
    machine = Machine({os.getpid(): 300}, {300: "%4"})
    client.app.state.terminal_run = machine.run
    headers = {"X-Requested-With": "hub-for-claude"}
    answer = client.post("/api/workflows/terminal", json={"account": "work", "session": "alive"}, headers=headers)
    assert answer.json() == {"jumped": True}
    assert ["tmux", "select-pane", "-t", "%4"] in machine.ran


def test_a_prompt_is_typed_into_the_terminal_that_holds_the_session(client, layout):
    from hub_for_claude.workflows.conftest import write_session
    from hub_for_claude.workflows.session_terminal_test import Machine

    write_session(layout.account_dir("work"), pid=os.getpid(), sessionId="alive")
    machine = Machine({os.getpid(): 300}, {300: "%4"})
    client.app.state.terminal_run = machine.run
    headers = {"X-Requested-With": "hub-for-claude"}
    body = {"account": "work", "session": "alive", "text": "run the tests"}
    assert client.post("/api/workflows/prompt", json=body, headers=headers).json() == {"sent": True}
    assert ["tmux", "send-keys", "-t", "%4", "-l", "run the tests"] in machine.ran
    assert client.post("/api/workflows/prompt", json={**body, "text": " "}, headers=headers).status_code == 400
    client.app.state.terminal_run = Machine({os.getpid(): 1}, {300: "%4"}).run
    assert client.post("/api/workflows/prompt", json=body, headers=headers).status_code == 409


def test_the_terminal_programs_are_listed_with_their_availability(client):
    from hub_for_claude.workflows.session_terminal_test import Machine

    client.app.state.terminal_run = Machine({}, {}, tmux=False).run
    listed = {entry["name"]: entry for entry in client.get("/api/terminals").json()}
    assert listed["tmux"]["available"] is False
    assert listed["background"] == {
        "name": "background",
        "label": "Background process",
        "available": True,
        "headless": True,
    }


def test_a_new_session_starts_in_the_chosen_terminal_with_the_account_of_the_request(client, layout, tmp_path):
    from hub_for_claude.workflows.session_terminal_test import Machine

    machine = Machine({}, {})
    client.app.state.terminal_run = machine.run
    headers = {"X-Requested-With": "hub-for-claude"}
    body = {"account": "work", "directory": str(tmp_path), "prompt": "hello", "backend": "tmux"}
    assert client.post("/api/sessions/start", json=body, headers=headers).json() == {"started": True}
    window = next(command for command in machine.ran if command[:2] == ["tmux", "new-window"])
    assert window[2:4] == ["-c", str(tmp_path)]
    assert f"CLAUDE_CONFIG_DIR={layout.account_dir('work')}" in window[4] and "hello" in window[4]
    assert (
        client.post("/api/sessions/start", json={**body, "directory": "/no/such"}, headers=headers).status_code == 400
    )
    assert client.post("/api/sessions/start", json={**body, "backend": "herdr"}, headers=headers).status_code == 409
    assert client.post("/api/sessions/start", json={**body, "account": "nobody"}, headers=headers).status_code == 400


def test_a_background_session_needs_a_prompt_and_runs_detached(client, layout, tmp_path):
    started = []
    client.app.state.start_process = lambda command, directory, log: started.append((command, directory, log)) or True
    client.app.state.terminal_log_directory = tmp_path / "logs"
    headers = {"X-Requested-With": "hub-for-claude"}
    body = {"account": "work", "directory": str(tmp_path), "prompt": "", "backend": "background"}
    assert client.post("/api/sessions/start", json=body, headers=headers).status_code == 400
    answer = client.post("/api/sessions/start", json={**body, "prompt": "go"}, headers=headers)
    assert answer.json() == {"started": True}
    assert started[0][0][-2:] == ["-p", "go"]


def running_work_session(layout, tmp_path):
    from hub_for_claude.workflows.conftest import write_session

    write_session(layout.account_dir("work"), pid=os.getpid(), sessionId="alive", cwd=str(tmp_path))
    return {"account": "work", "session": "alive"}


def test_a_comment_on_a_running_session_is_saved_listed_and_resolved(client, layout, tmp_path):
    who = running_work_session(layout, tmp_path)
    body = {**who, "kind": "diff", "path": "a.py", "line": 3, "context": "+ x = 1", "text": "Use a constant."}
    saved = client.post("/api/workflows/comments", json=body, headers=HEADERS).json()
    assert saved["cwd"] == str(tmp_path)
    assert [entry["text"] for entry in client.get("/api/workflows/comments", params=who).json()] == ["Use a constant."]
    resolve = {**who, "action": "resolve", "id": saved["id"]}
    assert client.post("/api/workflows/comments", json=resolve, headers=HEADERS).json()[0]["resolved"] is True
    remove = {**who, "action": "remove", "id": saved["id"]}
    assert client.post("/api/workflows/comments", json=remove, headers=HEADERS).json() == []


def test_comments_need_a_running_session_and_some_text(client, layout, tmp_path):
    who = running_work_session(layout, tmp_path)
    ghost = {"account": "work", "session": "gone", "kind": "diff", "text": "x"}
    assert client.post("/api/workflows/comments", json=ghost, headers=HEADERS).status_code == 404
    assert client.get("/api/workflows/comments", params={"account": "work", "session": "gone"}).status_code == 404
    empty = {**who, "kind": "diff", "text": ""}
    assert client.post("/api/workflows/comments", json=empty, headers=HEADERS).status_code == 400


def board_in(client, tmp_path, live=None):
    from hub_for_claude.workflows.task_board import TaskBoard

    def git(folder, arguments):
        if arguments[:2] == ["rev-parse", "--show-toplevel"]:
            return 0, f"{folder}\n"
        return 0, "abc123\n" if arguments[0] == "rev-parse" else ""

    board = TaskBoard(tmp_path / "tasks.json", tmp_path / "trees", lambda: live or [], lambda task: True, git)
    client.app.state.tasks = board
    client.app.state.git = git
    return board


def test_a_task_is_added_listed_started_and_cancelled_through_the_api(client, layout, tmp_path):
    from hub_for_claude.workflows.session_terminal_test import Machine

    client.app.state.terminal_run = Machine({}, {}).run
    board_in(client, tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    body = {"account": "work", "directory": str(project), "prompt": "fix it", "backend": "tmux"}
    assert client.post("/api/tasks", json=body, headers=HEADERS).status_code == 200
    queued = client.post("/api/tasks", json={**body, "prompt": "second"}, headers=HEADERS).json()["task"]
    assert client.post("/api/tasks", json={**body, "prompt": " "}, headers=HEADERS).status_code == 400
    assert client.post("/api/tasks", json={**body, "account": "nobody"}, headers=HEADERS).status_code == 400
    assert client.post("/api/tasks", json={**body, "backend": "herdr"}, headers=HEADERS).status_code == 409
    listed = client.get("/api/tasks").json()
    assert [task["status"] for task in listed["tasks"]] == ["running", "running"] and listed["limit"] == 3
    assert client.post("/api/tasks/action", json={"id": queued["id"], "action": "cancel"}, headers=HEADERS).json() == {
        "done": False
    }
    assert (
        client.post("/api/tasks/action", json={"id": queued["id"], "action": "explode"}, headers=HEADERS).status_code
        == 400
    )


def test_task_changes_come_from_the_stored_folder_only(client, layout, tmp_path):
    board = board_in(client, tmp_path)
    assert client.get("/api/tasks/changes", params={"id": "nope"}).status_code == 404
    project = tmp_path / "project"
    project.mkdir()
    task = board.add("work", project, "p", "tmux")
    assert client.get("/api/tasks/changes", params={"id": task["id"]}).status_code == 404


TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63fccfc050cf00040585018084a98c210000000049454e44ae426082"
)


@pytest.fixture
def media_upload(layout):
    folder = layout.account_dir("work") / "uploads" / "sess-1"
    folder.mkdir(parents=True)
    (folder / "shot.png").write_bytes(TINY_PNG)
    (folder / "page.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    return folder


def media_items(client, **params):
    return {item["name"]: item for item in client.get("/api/media", params=params).json()["items"]}


def test_media_lists_items_with_the_contract_fields(client, media_upload):
    body = client.get("/api/media").json()
    assert set(body) == {"items", "omitted", "accounts"}
    item = media_items(client)["shot.png"]
    assert set(item) == {"id", "name", "kind", "origin", "account", "project", "session", "path", "mime", "size", "at"}
    assert (item["origin"], item["kind"], item["account"], item["session"]) == ("shared", "image", "work", "sess-1")


def test_media_account_filter_and_unknown_account(client, media_upload):
    assert "shot.png" in media_items(client, account="work")
    assert media_items(client, account="personal") == {}
    assert client.get("/api/media", params={"account": "ghost"}).status_code == 404


def test_media_file_is_served_with_safe_headers(client, media_upload):
    item = media_items(client)["shot.png"]
    response = client.get("/api/media/file", params={"id": item["id"]})
    assert response.content == TINY_PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, max-age=60"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-disposition" not in response.headers


def test_media_html_is_sandboxed_and_download_is_an_attachment(client, media_upload):
    item = media_items(client)["page.html"]
    response = client.get("/api/media/file", params={"id": item["id"], "download": "1"})
    assert response.headers["content-security-policy"].startswith("sandbox;")
    assert response.headers["content-disposition"].startswith("attachment;")


def test_media_file_rejects_unknown_and_path_ids(client, media_upload):
    for forged in ("nope", "/etc/passwd", "../../etc/passwd", str(media_upload / "shot.png"), ""):
        assert client.get("/api/media/file", params={"id": forged}).status_code == 404
    assert client.get("/api/media/file").status_code == 404


def test_media_file_is_refused_when_the_file_became_a_link(client, media_upload, tmp_path):
    item = media_items(client)["shot.png"]
    (media_upload / "shot.png").unlink()
    (media_upload / "shot.png").symlink_to(tmp_path)
    assert client.get("/api/media/file", params={"id": item["id"]}).status_code == 404


def test_media_pasted_image_is_decoded_from_the_transcript(client, layout):
    import base64
    import json

    block = {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(TINY_PNG).decode()},
    }
    entry = {
        "type": "user",
        "cwd": "/home/a/shop",
        "timestamp": "2026-12-01T10:00:00.000Z",
        "message": {"content": [block]},
    }
    folder = layout.account_dir("work") / "projects" / "-home-a-shop"
    folder.mkdir(parents=True)
    (folder / "sess-2.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    item = next(iter(media_items(client).values()))
    assert (item["origin"], item["path"], item["project"]) == ("pasted", "", "shop")
    assert client.get("/api/media/file", params={"id": item["id"]}).content == TINY_PNG


def test_media_open_uses_the_desktop_and_refuses_other_actions(layout, tmp_path, media_upload):
    launched = []
    desktop = Desktop(which=lambda name: "/usr/bin/" + name, launch=launched.append, platform="linux")
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}, desktop=desktop))
    item = media_items(client)["shot.png"]
    opened = client.post("/api/media/open", json={"id": item["id"], "action": "folder"}, headers=HEADERS)
    assert opened.status_code == 200
    assert launched == [["xdg-open", str(media_upload)]]
    bad = client.post("/api/media/open", json={"id": item["id"], "action": "delete"}, headers=HEADERS)
    assert bad.status_code == 400
    missing = client.post("/api/media/open", json={"id": "nope", "action": "folder"}, headers=HEADERS)
    assert missing.status_code == 404
    assert client.post("/api/media/open", json={"id": item["id"], "action": "folder"}).status_code == 403


def test_page_policy_lets_the_preview_frame_and_play_files(client):
    policy = client.get("/").headers["Content-Security-Policy"]
    assert "frame-src 'self'" in policy
    assert "media-src 'self'" in policy


def test_media_editor_action_refuses_scripts_and_programs(layout, tmp_path, media_upload):
    launched = []
    desktop = Desktop(which=lambda name: "/usr/bin/" + name, launch=launched.append, platform="linux")
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}, desktop=desktop))
    page = media_items(client)["page.html"]
    body = {"id": page["id"], "action": "editor", "editor": "default"}
    assert client.post("/api/media/open", json=body, headers=HEADERS).status_code == 400
    assert launched == []


def remote_board_in(client, layout, tmp_path):
    from hub_for_claude import remotes
    from hub_for_claude.remotes_test import NOW, Service, session, write_login

    write_login(layout, "personal")
    service = Service([[session("1", "vm", "Man in the middle")]])
    board = remotes.RemoteBoard(layout, tmp_path / "remotes.json", service, lambda: NOW)
    client.app.state.remotes = board
    return board


def test_a_remote_is_listed_named_and_forgotten_through_the_api(client, layout, tmp_path):
    remote_board_in(client, layout, tmp_path)
    listed = client.get("/api/remotes").json()
    assert [(item["machineId"], item["known"]) for item in listed["machines"]] == [("vm", False)]
    body = {"machineId": "vm", "label": "Proxmox VM", "enabled": True}
    named = client.post("/api/remotes", json=body, headers=HEADERS).json()
    assert [(item["label"], item["known"]) for item in named["machines"]] == [("Proxmox VM", True)]
    assert named["machines"][0]["sessions"][0]["title"] == "Man in the middle"
    forgotten = client.post("/api/remotes/forget", json={"machineId": "vm"}, headers=HEADERS).json()
    assert [item["known"] for item in forgotten["machines"]] == [False]


def test_a_remote_needs_a_machine_id(client, layout, tmp_path):
    remote_board_in(client, layout, tmp_path)
    assert client.post("/api/remotes", json={"label": "x"}, headers=HEADERS).status_code == 400


def test_a_session_link_on_claude_ai_can_be_opened(layout, tmp_path):
    opened = []
    desktop = Desktop(open_page=lambda url: opened.append(url) or True)
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}, desktop=desktop))
    url = "https://claude.ai/code/session_01Abc"
    assert client.post("/api/open-url", json={"url": url}, headers=HEADERS).status_code == 200
    assert (
        client.post("/api/open-url", json={"url": "https://claude.ai/settings/profile"}, headers=HEADERS).status_code
        == 400
    )
    assert opened == [url]


def ssh_board_in(client, layout, tmp_path, sent):
    from hub_for_claude import remotes
    from hub_for_claude.remotes_test import NOW
    from hub_for_claude.ssh_remotes_test import FakeSsh, record, write_config

    write_config(layout, [{"name": "VM", "host": "vm.lan"}])
    run = FakeSsh(record(5, screen="claude") + record(6))
    board = remotes.RemoteBoard(
        layout, tmp_path / "remotes.json", lambda *_: (200, '{"data": []}'), lambda: NOW, ssh_run=run
    )
    client.app.state.remotes = board
    return run


def test_a_terminal_for_an_ssh_session_attaches_to_its_screen_session(client, layout, tmp_path):
    ssh_board_in(client, layout, tmp_path, [])
    calls = []
    client.app.state.terminal_run = lambda command: calls.append(command) or (0, "")
    body = {"machineId": "ssh:VM", "sessionId": "id-5"}

    answer = client.post("/api/remotes/terminal", json=body, headers=HEADERS)

    assert answer.status_code == 200 and answer.json()["opened"] is True
    launched = [command for command in calls if command[:2] == ["tmux", "new-window"]]
    assert launched and "ssh -t -- vm.lan screen -U -x claude" in launched[0][-1]


def test_a_session_without_a_screen_session_has_no_terminal_and_no_prompt(client, layout, tmp_path):
    ssh_board_in(client, layout, tmp_path, [])
    body = {"machineId": "ssh:VM", "sessionId": "id-6", "text": "hi"}

    assert client.post("/api/remotes/terminal", json=body, headers=HEADERS).status_code == 404
    assert client.post("/api/remotes/prompt", json=body, headers=HEADERS).status_code == 404


def test_a_prompt_for_an_ssh_session_goes_over_ssh(client, layout, tmp_path):
    run = ssh_board_in(client, layout, tmp_path, [])
    body = {"machineId": "ssh:VM", "sessionId": "id-5", "text": "run the tests"}

    answer = client.post("/api/remotes/prompt", json=body, headers=HEADERS)

    assert answer.json() == {"sent": True}
    assert run.calls[-1][1] == "run the tests"

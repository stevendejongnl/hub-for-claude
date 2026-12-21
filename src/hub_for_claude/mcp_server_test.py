import asyncio
import subprocess
import sys

import pytest
from mcp import Client, StdioServerParameters, stdio_client

from hub_for_claude.mcp_server import create_server, repository_identity
from hub_for_claude.conftest import make_note

SLUG = "-nowhere-shop"


def call(layout, name, arguments=None):
    async def run():
        async with Client(create_server(layout)) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def result_of(layout, name, arguments=None):
    result = call(layout, name, arguments)
    assert not result.is_error, result.content
    return result.structured_content


def snapshot(root):
    return {str(path): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


@pytest.fixture
def notes(write_note):
    write_note("work", SLUG, "deploy.md", make_note("deploy", "how to ship"))
    write_note("personal", SLUG, "colour.md", make_note("colour", "likes blue").replace("type: feedback", "type: user"))


@pytest.mark.parametrize(
    "url",
    [
        "git@Example.com:team/shop.git",
        "ssh://git@example.com:2222/team/shop.git",
        "https://example.com/team/shop/",
    ],
)
def test_repository_identity_is_the_same_for_every_remote_form(url):
    assert repository_identity(url) == "example.com/team/shop"


def test_local_remote_has_no_repository_identity():
    assert repository_identity("/srv/git/shop.git") == ""


def test_every_tool_is_marked_read_only(layout):
    async def run():
        async with Client(create_server(layout)) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(run())
    assert tools and all(tool.annotations.read_only_hint for tool in tools)


def test_export_leaves_out_user_notes_by_default(layout, notes):
    exported = result_of(layout, "export_project_notes", {"project": SLUG})
    assert [note["name"] for note in exported["notes"]] == ["deploy"]
    assert exported["left_out"] == 1
    assert "Body of deploy." in exported["notes"][0]["raw"]
    everything = result_of(layout, "export_project_notes", {"project": SLUG, "include_user_notes": True})
    assert everything["total"] == 2 and everything["left_out"] == 0


def test_export_pages(layout, notes):
    arguments = {"project": SLUG, "include_user_notes": True, "limit": 1}
    first = result_of(layout, "export_project_notes", arguments)
    second = result_of(layout, "export_project_notes", {**arguments, "offset": first["next_offset"]})
    assert second["next_offset"] is None
    assert first["notes"][0]["filename"] != second["notes"][0]["filename"]


def test_project_is_found_by_repository(layout, write_note, tmp_path):
    folder = tmp_path / "checkout"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    remote = "git@example.com:team/shop.git"
    subprocess.run(["git", "-C", str(folder), "remote", "add", "origin", remote], check=True)
    slug = "".join(character if character.isalnum() else "-" for character in str(folder))
    write_note("work", slug, "deploy.md", make_note("deploy"))
    exported = result_of(layout, "export_project_notes", {"project": "https://example.com/team/shop"})
    assert exported["project"]["repository"] == "example.com/team/shop"
    assert exported["total"] == 1


def test_search_and_read_a_note(layout, notes):
    found = result_of(layout, "list_notes", {"query": "SHIP body"})["notes"]
    assert [note["filename"] for note in found] == ["deploy.md"]
    note = result_of(layout, "get_note", {"account": "work", "slug": SLUG, "filename": "deploy.md"})
    assert "Body of deploy." in note["raw"]


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("read_file", {"path": "/etc/hostname"}),
        ("get_note", {"account": "work", "slug": "..", "filename": "deploy.md"}),
        ("get_note", {"account": "nobody", "slug": SLUG, "filename": "deploy.md"}),
        ("export_project_notes", {"project": "no-such-project"}),
        ("list_tools", {"category": "passwords"}),
    ],
)
def test_bad_requests_are_errors(layout, notes, name, arguments):
    assert call(layout, name, arguments).is_error


def test_errors_tell_the_caller_what_to_do(layout, notes):
    result = call(layout, "export_project_notes", {"project": "no-such-project"})
    assert "Call list_projects" in result.content[0].text


def test_no_tool_changes_files(layout, notes):
    before = snapshot(layout.claude_root)
    for name, arguments in [
        ("list_projects", {}),
        ("list_notes", {}),
        ("export_project_notes", {"project": SLUG}),
        ("get_project", {"project": SLUG}),
        ("list_tools", {"category": "skills"}),
        ("get_usage", {}),
        ("check_health", {}),
    ]:
        result_of(layout, name, arguments)
    assert snapshot(layout.claude_root) == before


def test_command_serves_over_stdio(layout, notes):
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "hub_for_claude", "--root", str(layout.claude_root), "mcp"]
    )

    async def run():
        async with Client(stdio_client(parameters)) as client:
            return await client.call_tool("list_notes", {})

    assert asyncio.run(run()).structured_content["total"] == 2


def test_review_comments_are_listed_for_a_folder_and_skip_resolved_ones(layout):
    from hub_for_claude.workflows.session_comments import add_comment, update_comment

    account = layout.account_dir("work")
    fields = {"kind": "diff", "path": "a.py", "line": 3, "context": "+ x = 1", "text": "Use a constant."}
    add_comment(account, "one", fields, "/work/shop", new_id="a")
    add_comment(account, "one", {**fields, "text": "Done already."}, "/work/shop", new_id="b")
    add_comment(account, "two", fields, "/work/blog", new_id="c")
    update_comment(account, "one", "b", resolved=True)
    everything = result_of(layout, "get_review_comments")
    assert sorted(entry["id"] for entry in everything["comments"]) == ["a", "c"]
    shop = result_of(layout, "get_review_comments", {"folder": "/work/shop"})
    found = [(entry["id"], entry["account"], entry["text"]) for entry in shop["comments"]]
    assert found == [("a", "work", "Use a constant.")]

import json

import pytest
from starlette.testclient import TestClient

from hub_for_claude import external
from hub_for_claude.external import Desktop
from hub_for_claude.server import create_app
from hub_for_claude.conftest import make_note

SLUG = "-home-test"
HEADERS = {"X-Requested-With": "hub-for-claude"}


def computer(tools=(), variables=None, launched=None):
    started = launched if launched is not None else []
    return Desktop(variables=variables or {}, platform="linux", launch=started.append,
                   which=lambda name: f"/usr/bin/{name}" if name in tools else None)


def write_editors(directory, entries):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "editors.json").write_text(json.dumps(entries), encoding="utf-8")


@pytest.fixture
def launched():
    return []


def client_with(layout, tmp_path, desktop):
    return TestClient(create_app(layout, tmp_path / "trash", {"testserver"}, desktop=desktop))


@pytest.fixture
def client(layout, tmp_path, launched):
    return client_with(layout, tmp_path, computer({"code"}, launched=launched))


def test_terminal_editor_uses_editor_variable_and_terminal(tmp_path):
    desktop = computer({"alacritty"}, {"EDITOR": "nvim -u NONE"})
    path = tmp_path / "n.md"
    assert external.terminal_command(path, desktop) == ["alacritty", "-e", "nvim", "-u", "NONE", str(path)]


def test_no_terminal_means_no_terminal_editor(tmp_path):
    assert external.terminal_command(tmp_path / "n.md", computer(variables={"EDITOR": "vim"})) is None


def test_custom_editor_from_config_needs_placeholder(tmp_path):
    write_editors(tmp_path, [{"name": "Neovide", "command": ["neovide", "{file}"]},
                             {"name": "Bad", "command": ["neovide"]}])
    assert [item["label"] for item in external.custom_editors(tmp_path)] == ["Neovide"]


def test_open_note_launches_chosen_editor(client, write_note, launched):
    note = write_note("work", SLUG, "a.md", make_note("a"))
    body = {"kind": "note", "account": "work", "slug": SLUG, "filename": "a.md", "editor": "code"}
    response = client.post("/api/open-external", json=body, headers=HEADERS)
    assert response.status_code == 200
    assert launched == [["code", str(note)]]


def test_open_refuses_unknown_editor_and_unlisted_paths(client, write_note, launched):
    write_note("work", SLUG, "a.md", make_note("a"))
    unknown = {"kind": "note", "account": "work", "slug": SLUG, "filename": "a.md", "editor": "rm"}
    escape = {"kind": "note", "account": "work", "slug": SLUG, "filename": "../../x.md", "editor": "code"}
    unlisted = {"kind": "file", "path": "/etc/passwd", "editor": "code"}
    for body in (unknown, escape, unlisted):
        assert client.post("/api/open-external", json=body, headers=HEADERS).status_code == 400
    assert launched == []


def test_default_custom_editor_is_listed_first(tmp_path):
    write_editors(tmp_path, [{"name": "Plain", "command": ["a", "{file}"]},
                             {"name": "Mine", "command": ["b", "{file}"], "default": True}])
    labels = [item["label"] for item in external.list_editors(tmp_path, computer({"code"}))]
    assert labels[0] == "Mine"
    assert labels.index("Plain") > labels.index("VS Code")

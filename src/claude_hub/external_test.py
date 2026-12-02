import json

import pytest
from starlette.testclient import TestClient

from claude_hub import external
from claude_hub.server import create_app
from claude_hub.conftest import make_note

SLUG = "-home-test"
HEADERS = {"X-Requested-With": "claude-hub"}


@pytest.fixture
def launched(monkeypatch):
    commands = []
    monkeypatch.setattr(external.subprocess, "Popen", lambda command, **kwargs: commands.append(command))
    return commands


@pytest.fixture
def only_tools(monkeypatch):
    def set_tools(names):
        monkeypatch.setattr(external.shutil, "which", lambda name: f"/usr/bin/{name}" if name in names else None)

    return set_tools


@pytest.fixture
def client(layout, tmp_path):
    return TestClient(create_app(layout, tmp_path / "trash", {"testserver"}))


def test_terminal_editor_uses_editor_variable_and_terminal(monkeypatch, only_tools, tmp_path):
    only_tools({"alacritty"})
    monkeypatch.setattr(external.sys, "platform", "linux")
    monkeypatch.delenv("TERMINAL", raising=False)
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", "nvim -u NONE")
    path = tmp_path / "n.md"
    assert external.terminal_command(path) == ["alacritty", "-e", "nvim", "-u", "NONE", str(path)]


def test_no_terminal_means_no_terminal_editor(monkeypatch, only_tools, tmp_path):
    only_tools(set())
    monkeypatch.setattr(external.sys, "platform", "linux")
    monkeypatch.delenv("TERMINAL", raising=False)
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", "vim")
    assert external.terminal_command(tmp_path / "n.md") is None


def test_custom_editor_from_config_needs_placeholder(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "claude-hub").mkdir()
    entries = [{"name": "Neovide", "command": ["neovide", "{file}"]}, {"name": "Bad", "command": ["neovide"]}]
    (tmp_path / "claude-hub" / "editors.json").write_text(json.dumps(entries), encoding="utf-8")
    assert [item["label"] for item in external.custom_editors()] == ["Neovide"]


def test_open_note_launches_chosen_editor(client, layout, write_note, only_tools, launched):
    only_tools({"code"})
    note = write_note("work", SLUG, "a.md", make_note("a"))
    body = {"kind": "note", "account": "work", "slug": SLUG, "filename": "a.md", "editor": "code"}
    response = client.post("/api/open-external", json=body, headers=HEADERS)
    assert response.status_code == 200
    assert launched == [["code", str(note)]]


def test_open_refuses_unknown_editor_and_unlisted_paths(client, write_note, only_tools, launched):
    only_tools({"code"})
    write_note("work", SLUG, "a.md", make_note("a"))
    unknown = {"kind": "note", "account": "work", "slug": SLUG, "filename": "a.md", "editor": "rm"}
    escape = {"kind": "note", "account": "work", "slug": SLUG, "filename": "../../x.md", "editor": "code"}
    unlisted = {"kind": "file", "path": "/etc/passwd", "editor": "code"}
    for body in (unknown, escape, unlisted):
        assert client.post("/api/open-external", json=body, headers=HEADERS).status_code == 400
    assert launched == []


def test_default_custom_editor_is_listed_first(monkeypatch, only_tools, tmp_path):
    only_tools({"code"})
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "claude-hub").mkdir()
    entries = [
        {"name": "Plain", "command": ["a", "{file}"]},
        {"name": "Mine", "command": ["b", "{file}"], "default": True},
    ]
    (tmp_path / "claude-hub" / "editors.json").write_text(json.dumps(entries), encoding="utf-8")
    labels = [item["label"] for item in external.list_editors()]
    assert labels[0] == "Mine"
    assert labels.index("Plain") > labels.index("VS Code")

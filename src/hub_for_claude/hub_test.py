import json

import pytest
from starlette.testclient import TestClient

from hub_for_claude.paths import sanitize
from hub_for_claude.redact import redact_arguments, redact_command, redact_url
from hub_for_claude.server import create_app
from hub_for_claude.conftest import make_note

HEADERS = {"X-Requested-With": "hub-for-claude"}


@pytest.fixture
def client(layout, tmp_path):
    return TestClient(create_app(layout, tmp_path / "trash", {"testserver"}))


@pytest.fixture
def project(tmp_path, layout, write_note):
    directory = tmp_path / "shop"
    (directory / ".claude" / "commands").mkdir(parents=True)
    (directory / "CLAUDE.md").write_text("# Shop\n\nRun `make test`.\n", encoding="utf-8")
    (directory / "AGENTS.md").write_text("Agents rules.\n", encoding="utf-8")
    (directory / ".claude" / "commands" / "ship.md").write_text("Ship it.\n", encoding="utf-8")
    slug = sanitize(str(directory))
    write_note("work", slug, "feedback_a.md", make_note("a"))
    return directory, slug


def test_project_lists_instruction_files_and_notes(client, project):
    directory, slug = project
    listing = {item["path"]: item for item in client.get("/api/projects").json()}
    assert listing[str(directory)]["file_count"] == 3
    detail = client.get("/api/project", params={"slug": slug}).json()
    labels = sorted(record["label"] for record in detail["files"])
    assert labels == [".claude/commands/ship.md", "AGENTS.md", "CLAUDE.md"]
    assert [note["filename"] for note in detail["notes"]] == ["feedback_a.md"]


def test_project_gets_folder_name_and_path_subtitle(client, project):
    directory, slug = project
    listing = {item["path"]: item for item in client.get("/api/projects").json()}
    assert listing[str(directory)]["name"] == directory.name
    assert listing[str(directory)]["subtitle"].endswith(directory.name)
    notes = client.get("/api/notes").json()
    shop_notes = [note for note in notes if note["slug"] == slug]
    assert shop_notes and shop_notes[0]["project_title"] == directory.name


def test_file_is_rendered_and_can_be_saved_once(client, project):
    directory, _ = project
    path = str(directory / "CLAUDE.md")
    opened = client.get("/api/file", params={"path": path}).json()
    assert "<h1>Shop</h1>" in opened["html"]
    body = {"path": path, "raw": "# Changed\n", "modified_ns": opened["modified_ns"]}
    assert client.put("/api/file", json=body, headers=HEADERS).status_code == 200
    assert (directory / "CLAUDE.md").read_text() == "# Changed\n"
    assert client.put("/api/file", json=body, headers=HEADERS).status_code == 409


def test_unlisted_paths_are_refused(client, project, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("no", encoding="utf-8")
    assert client.get("/api/file", params={"path": str(outside)}).status_code == 404
    body = {"path": str(outside), "raw": "x", "modified_ns": 0}
    assert client.put("/api/file", json=body, headers=HEADERS).status_code == 400
    assert outside.read_text() == "no"


def test_skills_are_listed_but_read_only(client, layout):
    skill = layout.accounts_root / "work" / "skills" / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: demo\ndescription: A demo.\n---\nBody\n", encoding="utf-8")
    skills = client.get("/api/inventory").json()["skills"]
    assert [(item["name"], item["accounts"]) for item in skills] == [("demo", ["work"])]
    body = {"path": str(skill / "SKILL.md"), "raw": "x", "modified_ns": 0}
    assert client.put("/api/file", json=body, headers=HEADERS).status_code == 400


def test_mcp_servers_never_show_secret_values(client, layout):
    configuration = {
        "mcpServers": {
            "tracker": {
                "type": "stdio",
                "command": "uvx",
                "args": ["tracker", "--token", "abc123"],
                "env": {"API_KEY": "supersecretvalue"},
            },
            "remote": {
                "type": "http",
                "url": "https://host.example/mcp/0123456789abcdef0123456789abcdef?k=1",
                "headers": {"Authorization": "Bearer zzz"},
            },
        }
    }
    (layout.accounts_root / "work" / ".claude.json").write_text(json.dumps(configuration), encoding="utf-8")
    text = client.get("/api/inventory").text
    for secret in ("abc123", "supersecretvalue", "0123456789abcdef", "Bearer zzz", "k=1"):
        assert secret not in text
    assert "API_KEY" in text


def test_redaction_helpers():
    assert redact_arguments(["run", "--api-key", "x", "--password=y"]) == ["run", "--api-key", "***", "--password=***"]
    assert redact_url("https://a.example/api/mcp") == "https://a.example/api/mcp"
    assert "abcdefabcdefabcdefabcdefabcd" not in redact_command("tool abcdefabcdefabcdefabcdefabcd")


def test_single_account_in_the_claude_directory_is_found(tmp_path):
    from hub_for_claude.sync import Layout

    root = tmp_path / "dot-claude"
    (root / "projects" / "-tmp-demo" / "memory").mkdir(parents=True)
    layout = Layout(root, config_directory=tmp_path / "configuration")
    assert layout.account_names() == ["default"]
    assert not layout.can_share()
    assert layout.memory_dir("default", "-tmp-demo") == root / "projects" / "-tmp-demo" / "memory"


def test_accounts_can_be_named_by_hand(tmp_path):
    from hub_for_claude.sync import Layout

    first, second = tmp_path / "a", tmp_path / "b"
    (first / "projects").mkdir(parents=True)
    (second / "projects").mkdir(parents=True)
    layout = Layout(tmp_path / "root", {"home": first, "office": second}, tmp_path / "configuration")
    assert layout.account_names() == ["home", "office"]
    assert layout.can_share()


def test_sharing_is_refused_with_one_account(tmp_path):
    import pytest

    from hub_for_claude.sync import Layout, share_note

    root = tmp_path / "dot-claude"
    (root / "projects" / "-tmp-demo" / "memory").mkdir(parents=True)
    (root / "projects" / "-tmp-demo" / "memory" / "a.md").write_text("---\nname: a\n---\nx\n", encoding="utf-8")
    with pytest.raises(ValueError, match="two accounts"):
        share_note(Layout(root, config_directory=tmp_path / "configuration"), "default", "-tmp-demo", "a.md")

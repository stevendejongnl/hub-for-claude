import json
import stat

import pytest
from starlette.testclient import TestClient

from hub_for_claude import inventory, removal
from hub_for_claude.server import create_app


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def only(layout, category):
    (record,) = inventory.build_inventory(layout)[category]
    return record


def test_skill_folder_moves_to_trash(layout, tmp_path):
    skill = write(layout.account_dir("work") / "skills" / "demo" / "SKILL.md", "---\nname: Demo\n---\n").parent
    destination = removal.remove(layout, tmp_path / "trash", "skills", only(layout, "skills")["id"])
    assert not skill.exists()
    assert (destination / "SKILL.md").is_file()
    assert (destination.parent / "origin.txt").read_text().strip() == str(skill)


def test_command_file_moves_to_trash(layout, tmp_path):
    command = write(layout.account_dir("work") / "commands" / "go.md", "go")
    destination = removal.remove(layout, tmp_path / "trash", "commands", only(layout, "commands")["id"])
    assert not command.exists()
    assert destination.read_text() == "go"


def test_server_is_unregistered_from_every_account(layout, tmp_path):
    configuration = {"other": 1, "mcpServers": {"demo": {"command": "run", "env": {"NAME": "value"}}}}
    text = json.dumps(configuration)
    paths = [write(layout.account_dir(name) / ".claude.json", text) for name in ("work", "personal")]
    paths[0].chmod(0o600)
    folder = removal.remove(layout, tmp_path / "trash", "mcp_servers", only(layout, "mcp_servers")["id"])
    for path in paths:
        assert json.loads(path.read_text()) == {"other": 1, "mcpServers": {}}
    assert stat.S_IMODE(paths[0].stat().st_mode) == 0o600
    saved = sorted(folder.glob("*.json"))
    assert len(saved) == 2
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in saved)


def test_hook_removal_keeps_the_other_hooks(layout, tmp_path):
    hooks = [{"type": "command", "command": "first"}, {"type": "command", "command": "second"}]
    settings = write(layout.account_dir("work") / "settings.json", json.dumps({"hooks": {"Stop": [{"hooks": hooks}]}}))
    first = next(item for item in inventory.build_inventory(layout)["hooks"] if item["command"] == "first")
    removal.remove(layout, tmp_path / "trash", "hooks", first["id"])
    assert json.loads(settings.read_text()) == {"hooks": {"Stop": [{"hooks": [hooks[1]]}]}}


def test_unknown_entry_is_refused(layout, tmp_path):
    with pytest.raises(ValueError, match="no longer there"):
        removal.remove(layout, tmp_path / "trash", "skills", "nothing")


def test_endpoint_needs_confirmation(layout, tmp_path):
    command = write(layout.account_dir("work") / "commands" / "go.md", "go")
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}))
    body = {"category": "commands", "id": only(layout, "commands")["id"]}
    headers = {"X-Requested-With": "hub-for-claude"}
    assert client.post("/api/tools/remove", json=body, headers=headers).status_code == 400
    assert command.exists()
    assert client.post("/api/tools/remove", json={**body, "confirm": True}, headers=headers).status_code == 200
    assert not command.exists()

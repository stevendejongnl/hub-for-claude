import json

import pytest

from claude_hub import inventory, removal


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def install_plugin(layout, account, tmp_path):
    root = layout.account_dir(account)
    plugin = tmp_path / "cache" / "demo"
    write(plugin / ".mcp.json", {"mcpServers": {"helper": {"command": "run"}}})
    write(plugin / ".claude-plugin" / "plugin.json", {"mcpServers": "./.mcp.json"})
    write(root / "plugins" / "installed_plugins.json",
          {"plugins": {"demo@market": [{"scope": "user", "installPath": str(plugin)}]}})
    write(root / "settings.json", {"enabledPlugins": {"demo@market": True}})


def test_plugin_servers_are_listed_and_cannot_be_unregistered(layout, tmp_path):
    install_plugin(layout, "work", tmp_path)
    (server,) = inventory.build_inventory(layout)["mcp_servers"]
    assert (server["name"], server["scope"], server["plugin"], server["enabled"]) == ("helper", "plugin", "demo", True)
    with pytest.raises(ValueError, match="uninstall the plugin"):
        removal.remove(layout, tmp_path / "trash", "mcp_servers", server["id"])


def test_connectors_come_from_local_records(layout):
    root = layout.account_dir("work")
    write(root / ".claude.json", {"claudeAiMcpEverConnected": ["claude.ai Gmail", "claude.ai Slack"]})
    write(root / "mcp-needs-auth-cache.json", {"claude.ai Slack": {}, "plugin:other": {}})
    found = {item["name"]: item["status"] for item in inventory.build_inventory(layout)["connectors"]}
    assert found == {"Gmail": "connected before", "Slack": "needs authentication"}


def test_marketplaces_name_their_installed_plugins(layout, tmp_path):
    install_plugin(layout, "work", tmp_path)
    source = {"source": "git", "url": "https://example.com/market.git"}
    write(layout.account_dir("work") / "plugins" / "known_marketplaces.json", {"market": {"source": source}})
    (market,) = inventory.build_inventory(layout)["marketplaces"]
    assert market["target"] == "https://example.com/market.git"
    assert market["installed"] == ["demo"]


def test_marketplace_removal_runs_claude_for_each_account(layout, tmp_path, monkeypatch):
    for account in ("work", "personal"):
        path = layout.account_dir(account) / "plugins" / "known_marketplaces.json"
        write(path, {"market": {"source": {"source": "github", "repo": "a/b"}}})
    calls = []

    def record_call(layout, account, root, arguments):
        calls.append((account, arguments))

    monkeypatch.setattr(removal, "run_claude", record_call)
    (market,) = inventory.build_inventory(layout)["marketplaces"]
    removal.remove(layout, tmp_path / "trash", "marketplaces", market["id"])
    assert calls == [(name, ["plugin", "marketplace", "remove", "market"]) for name in ("personal", "work")]

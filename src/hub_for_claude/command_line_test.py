from hub_for_claude import command_line
from hub_for_claude.external import Desktop

URL = "http://127.0.0.1:8791/"


def computer(programs, launched, variables=None):
    return Desktop(
        variables=variables or {},
        which=lambda name: f"/usr/bin/{name}" if name in programs else None,
        executable=lambda path: False,
        launch=launched.append,
    )


def test_app_window_uses_dedicated_profile(tmp_path):
    launched = []
    desktop = computer({"chromium"}, launched, {"XDG_DATA_HOME": str(tmp_path)})
    assert command_line.open_app_window(URL, desktop) is True
    assert f"--app={URL}" in launched[0]
    assert f"--user-data-dir={tmp_path}/hub-for-claude/window-profile" in launched[0]


def test_app_window_falls_back_without_chromium():
    launched = []
    assert command_line.open_app_window(URL, computer(set(), launched)) is False
    assert launched == []

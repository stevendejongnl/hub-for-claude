def test_app_window_uses_dedicated_profile(monkeypatch, tmp_path):
    from claude_hub import command_line

    launched = []
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(command_line, "find_chromium", lambda: "/usr/bin/chromium")
    monkeypatch.setattr(command_line.subprocess, "Popen", lambda command, **kwargs: launched.append(command))
    assert command_line.open_app_window("http://127.0.0.1:8791/") is True
    assert "--app=http://127.0.0.1:8791/" in launched[0]
    assert f"--user-data-dir={tmp_path}/claude-hub/window-profile" in launched[0]


def test_app_window_falls_back_without_chromium(monkeypatch):
    from claude_hub import command_line

    monkeypatch.setattr(command_line, "find_chromium", lambda: None)
    assert command_line.open_app_window("http://127.0.0.1:8791/") is False

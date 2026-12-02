"""An install from before the rename keeps its data, its settings and its commands."""

from pathlib import Path

from hub_for_claude import legacy


def test_the_folder_of_the_old_name_moves_to_the_new_name(tmp_path):
    (tmp_path / "claude-hub" / "trash").mkdir(parents=True)
    legacy.move_folder(tmp_path)
    assert (tmp_path / "hub-for-claude" / "trash").is_dir()
    assert not (tmp_path / "claude-hub").exists()


def test_looking_up_a_folder_moves_nothing(tmp_path):
    (tmp_path / "claude-hub").mkdir()
    assert legacy.own_directory(tmp_path) == tmp_path / "claude-hub"
    assert not (tmp_path / "hub-for-claude").exists()


def test_an_existing_new_folder_wins_and_the_old_one_stays(tmp_path):
    (tmp_path / "claude-hub").mkdir()
    (tmp_path / "hub-for-claude").mkdir()
    legacy.move_folder(tmp_path)
    assert legacy.own_directory(tmp_path) == tmp_path / "hub-for-claude"
    assert (tmp_path / "claude-hub").is_dir()


def test_a_fresh_install_uses_the_new_name(tmp_path):
    legacy.move_folder(tmp_path)
    assert legacy.own_directory(tmp_path) == tmp_path / "hub-for-claude"
    assert not (tmp_path / "hub-for-claude").exists()


def test_a_folder_with_an_open_app_window_is_not_moved(tmp_path):
    profile = tmp_path / "claude-hub" / "window-profile"
    profile.mkdir(parents=True)
    (profile / "SingletonLock").symlink_to("host-1234")
    legacy.move_folder(tmp_path)
    assert legacy.own_directory(tmp_path) == tmp_path / "claude-hub"


def test_all_old_folders_move_for_the_given_environment_and_home(tmp_path):
    (tmp_path / ".config" / "claude-hub").mkdir(parents=True)
    (tmp_path / "elsewhere" / "claude-hub").mkdir(parents=True)
    legacy.move_old_folders({"XDG_DATA_HOME": str(tmp_path / "elsewhere")}, tmp_path)
    assert (tmp_path / ".config" / "hub-for-claude").is_dir()
    assert (tmp_path / "elsewhere" / "hub-for-claude").is_dir()


def test_the_old_environment_variable_still_counts():
    assert legacy.environment("ROOT", {"CLAUDE_HUB_ROOT": "/old"}) == "/old"
    assert legacy.environment("ROOT", {"CLAUDE_HUB_ROOT": "/old", "HUB_FOR_CLAUDE_ROOT": "/new"}) == "/new"


def test_the_old_module_name_still_starts_the_program():
    from claude_hub.command_line import main as old_main
    from hub_for_claude.command_line import main

    assert old_main is main


def test_both_command_names_are_installed():
    project = (Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'hub-for-claude = "hub_for_claude.command_line:main"' in project
    assert 'claude-hub = "hub_for_claude.command_line:main"' in project

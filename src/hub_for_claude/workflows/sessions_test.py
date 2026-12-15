from pathlib import Path
import os

from hub_for_claude.workflows.conftest import SESSION_ID, write_session
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.sessions import (
    process_is_alive,
    project_name,
    running_sessions,
    session_directory,
    session_entry,
)


def test_keeps_only_sessions_whose_process_is_alive(tmp_path):
    write_session(tmp_path, pid=1)
    write_session(tmp_path, pid=2, sessionId="other")
    found = running_sessions(tmp_path, lambda pid: pid == 1, Problems())
    assert [session["pid"] for session in found] == [1]


def test_reports_a_session_file_in_another_shape(tmp_path):
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / "7.json").write_text('{"id": 7}')
    problems = Problems()
    assert running_sessions(tmp_path, lambda pid: True, problems) == []
    assert problems.as_list() == ["7.json: a session file without sessionId or pid"]


def test_this_process_is_alive_and_a_bad_pid_is_not():
    assert process_is_alive(os.getpid())
    assert not process_is_alive("not a pid")


def test_finds_the_session_folder_in_any_project(tmp_path):
    folder = tmp_path / "projects" / "-home-alex-shop" / SESSION_ID
    folder.mkdir(parents=True)
    assert session_directory(tmp_path, SESSION_ID) == folder
    assert session_directory(tmp_path, "missing") is None


def test_session_entry_names_the_session_and_project(tmp_path):
    document = write_session(tmp_path)
    entry = session_entry("work", document, ["wf_1"])
    assert entry["name"] == "Shop audit"
    assert entry["account"] == "work"
    assert entry["runIds"] == ["wf_1"]
    assert entry["project"] == "shop"


def test_project_name_is_the_folder_name():
    assert project_name("/mnt/data/personal/3d-printing/hoard") == "hoard"
    assert project_name(str(Path.home())) == "Home folder"
    assert project_name("") == ""

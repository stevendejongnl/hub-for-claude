import os
import subprocess

import pytest

from hub_for_claude.workflows.session_changes import (
    HIDDEN_CONTENT,
    find_session_folder,
    read_changes,
)


def git(folder, *arguments):
    environment = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "PATH": os.environ["PATH"]}
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]
    command = ["git", *identity, *arguments]
    subprocess.run(command, cwd=folder, check=True, capture_output=True, env=environment)


@pytest.fixture
def repository(tmp_path):
    folder = tmp_path / "shop"
    folder.mkdir()
    git(folder, "init", "-q")
    (folder / "app.py").write_text("one\ntwo\nthree\n", encoding="utf-8")
    (folder / "old.txt").write_text("gone soon\n", encoding="utf-8")
    git(folder, "add", ".")
    git(folder, "commit", "-q", "-m", "start")
    return folder


def by_path(answer):
    return {entry["path"]: entry for entry in answer["files"]}


def test_a_clean_repository_has_no_changes(repository):
    answer = read_changes(repository)
    assert answer["repository"] is True
    assert answer["files"] == []
    assert answer["branch"] == "main"


def test_a_folder_without_git_says_so(tmp_path):
    assert read_changes(tmp_path) == {"repository": False, "files": [], "branch": "", "omitted": 0}


def test_a_missing_folder_says_so(tmp_path):
    assert read_changes(tmp_path / "nope")["repository"] is False


def test_modified_added_deleted_and_untracked_files_are_listed(repository):
    (repository / "app.py").write_text("one\nTWO\nthree\nfour\n", encoding="utf-8")
    (repository / "old.txt").unlink()
    (repository / "new.txt").write_text("fresh\n", encoding="utf-8")
    (repository / "staged.txt").write_text("staged\n", encoding="utf-8")
    git(repository, "add", "staged.txt")
    files = by_path(read_changes(repository))
    assert {path: entry["status"] for path, entry in files.items()} == {
        "app.py": "M",
        "old.txt": "D",
        "new.txt": "A",
        "staged.txt": "A",
    }
    assert (files["app.py"]["additions"], files["app.py"]["deletions"]) == (2, 1)
    assert "+TWO" in files["app.py"]["diff"] and "-two" in files["app.py"]["diff"]
    assert (files["new.txt"]["additions"], files["new.txt"]["deletions"]) == (1, 0)


def test_ignored_files_stay_out(repository):
    (repository / ".gitignore").write_text("*.log\n", encoding="utf-8")
    git(repository, "add", ".gitignore")
    git(repository, "commit", "-q", "-m", "ignore")
    (repository / "debug.log").write_text("noise\n", encoding="utf-8")
    assert read_changes(repository)["files"] == []


def test_a_repository_without_commits_lists_new_files(tmp_path):
    folder = tmp_path / "fresh"
    folder.mkdir()
    git(folder, "init", "-q")
    (folder / "a.txt").write_text("a\n", encoding="utf-8")
    git(folder, "add", "a.txt")
    (folder / "b.txt").write_text("b\n", encoding="utf-8")
    files = by_path(read_changes(folder))
    assert {path: entry["status"] for path, entry in files.items()} == {"a.txt": "A", "b.txt": "A"}


def test_a_subfolder_of_the_repository_still_shows_the_whole_repository(repository):
    (repository / "app.py").write_text("changed\n", encoding="utf-8")
    (repository / "src").mkdir()
    assert "app.py" in by_path(read_changes(repository / "src"))


def test_a_binary_file_has_no_diff_lines(repository):
    (repository / "logo.bin").write_bytes(b"\x00\x01\x02\x00" * 50)
    entry = by_path(read_changes(repository))["logo.bin"]
    assert entry["binary"] is True and entry["additions"] == 0


def test_a_long_diff_is_cut_and_says_so(repository):
    (repository / "big.txt").write_text("line\n" * 20000, encoding="utf-8")
    entry = by_path(read_changes(repository))["big.txt"]
    assert entry["truncated"] is True
    assert len(entry["diff"]) <= 20000
    assert entry["additions"] == 20000


def test_too_many_files_are_counted_not_listed(repository):
    for number in range(130):
        (repository / f"file{number:03}.txt").write_text("x\n", encoding="utf-8")
    answer = read_changes(repository)
    assert len(answer["files"]) == 100 and answer["omitted"] == 30


def test_the_content_of_secret_files_is_hidden(repository):
    (repository / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    (repository / "server.pem").write_text("KEY\n", encoding="utf-8")
    git(repository, "add", "-f", ".env", "server.pem")
    files = by_path(read_changes(repository))
    assert files[".env"]["diff"] == HIDDEN_CONTENT and files["server.pem"]["diff"] == HIDDEN_CONTENT
    assert "abc" not in str(files)


def test_a_renamed_file_shows_its_old_name(repository):
    git(repository, "mv", "app.py", "main.py")
    entry = by_path(read_changes(repository))["main.py"]
    assert entry["status"] == "R" and entry["oldPath"] == "app.py"


def test_a_path_with_spaces_and_unicode_is_kept_whole(repository):
    (repository / "my file é.txt").write_text("x\n", encoding="utf-8")
    assert "my file é.txt" in by_path(read_changes(repository))


def test_the_folder_comes_from_the_session_not_from_the_caller(tmp_path):
    account = tmp_path / "account"
    (account / "sessions").mkdir(parents=True)
    (account / "sessions" / "1.json").write_text(
        '{"sessionId": "abc-1", "pid": 1, "cwd": "/work/shop"}', encoding="utf-8"
    )
    assert find_session_folder(account, "abc-1", lambda _: True) == "/work/shop"
    assert find_session_folder(account, "other", lambda _: True) is None
    assert find_session_folder(account, "abc-1", lambda _: False) is None
    assert find_session_folder(account, "../x", lambda _: True) is None

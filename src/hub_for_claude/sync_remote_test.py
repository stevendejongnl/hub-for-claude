import subprocess

from hub_for_claude.projects import scan_projects
from hub_for_claude.sync import Layout, sync_all, sync_everywhere
from hub_for_claude.conftest import make_note

SLUG = "-home-test"


def git(*arguments):
    subprocess.run(["git", *arguments], check=True, capture_output=True)


def other_machine(tmp_path):
    claude_root = tmp_path / "other"
    for account in ("work", "personal"):
        (claude_root / "accounts" / account / "projects").mkdir(parents=True)
    return Layout(claude_root, config_directory=claude_root.parent / "configuration")


def connect(layout, tmp_path):
    remote = tmp_path / "bank.git"
    git("init", "-q", "--bare", str(remote))
    git("-C", str(layout.bank_root), "remote", "add", "origin", str(remote))
    git("-C", str(layout.bank_root), "push", "-q", "-u", "origin", "HEAD")
    return remote


def test_without_a_remote_nothing_leaves_the_machine(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    assert sync_everywhere(layout).remote is False


def test_shared_notes_travel_between_machines(layout, write_note, tmp_path):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    remote = connect(layout, tmp_path)
    second = other_machine(tmp_path)
    git("clone", "-q", str(remote), str(second.bank_root))
    write_note("work", SLUG, "feedback_new.md", make_note("new", scope="shared"))
    sent = sync_everywhere(layout)
    received = sync_everywhere(second)
    assert sent.remote and not sent.warnings
    assert not received.warnings
    assert (second.memory_dir("personal", SLUG) / "feedback_new.md").exists()


def test_unreachable_remote_is_a_warning(layout, write_note, tmp_path):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    remote = connect(layout, tmp_path)
    remote.rename(tmp_path / "gone.git")
    report = sync_everywhere(layout)
    assert any("could not pull" in message for message in report.warnings)


def test_projects_name_the_accounts_that_know_them(layout, write_note):
    write_note("work", SLUG, "feedback_work.md", make_note("work-note"))
    projects = {project["slugs"][0]: project for project in scan_projects(layout)["projects"]}
    assert projects[SLUG]["accounts"] == ["work"]

from hub_for_claude.cleanup import find_candidates, peer_slugs
from hub_for_claude.conftest import make_note

SLUG = "-nowhere-on-this-computer-project"


def write_project_note(write_note, text="Body with `/mnt/nowhere-at-all/file.txt` in it."):
    return write_note("personal", SLUG, "project_x.md", make_note("x", "a note").replace("Body of x.", text))


def write_peer_file(layout, text):
    layout.config_directory.mkdir(parents=True, exist_ok=True)
    (layout.config_directory / "peer-projects.txt").write_text(text, encoding="utf-8")


def kinds(layout):
    return sorted(reason["kind"] for item in find_candidates(layout) for reason in item["reasons"])


def test_a_missing_folder_and_a_dead_path_are_reported_by_default(layout, write_note):
    write_project_note(write_note)
    assert kinds(layout) == ["dead-path", "folder-missing"]


def test_a_project_listed_in_the_peer_file_skips_those_two_checks(layout, write_note):
    write_project_note(write_note)
    write_peer_file(layout, f"# on the leader only\n\n{SLUG}\n")
    assert kinds(layout) == []


def test_other_projects_are_still_checked(layout, write_note):
    write_project_note(write_note)
    write_peer_file(layout, "-some-other-project\n")
    assert kinds(layout) == ["dead-path", "folder-missing"]


def test_a_missing_peer_file_means_no_peer_projects(layout):
    assert peer_slugs(layout) == set()

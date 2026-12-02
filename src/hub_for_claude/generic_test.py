import pytest

from hub_for_claude.cleanup import find_candidates
from hub_for_claude.projects import scan_projects
from hub_for_claude.sync import GENERIC_SLUG, display_location, sync_all, unshare_note
from hub_for_claude.conftest import make_note


@pytest.fixture
def generic_note(layout):
    directory = layout.bank_dir(GENERIC_SLUG)
    directory.mkdir(parents=True)
    path = directory / "feedback_style.md"
    path.write_text(make_note("style", description="plain code", scope="shared"), encoding="utf-8")
    sync_all(layout)
    return path


def test_the_index_points_at_every_generic_note(layout, generic_note):
    index = (layout.bank_dir(GENERIC_SLUG) / "MEMORY.md").read_text()
    assert f"- [style]({display_location(generic_note)}) - plain code" in index
    assert sync_all(layout).changes == []


def test_generic_notes_are_not_linked_into_project_folders(layout, generic_note):
    assert not (layout.account_dir("work") / "projects" / GENERIC_SLUG).exists()


def test_generic_is_a_project_of_its_own(layout, generic_note):
    project = next(item for item in scan_projects(layout)["projects"] if item["slugs"] == [GENERIC_SLUG])
    assert (project["name"], project["exists"], project["note_count"]) == ("Generic", True, 1)


def test_generic_notes_are_not_reported_as_a_missing_folder(layout, generic_note):
    assert find_candidates(layout) == []


def test_a_generic_note_cannot_move_to_one_account(layout, generic_note):
    with pytest.raises(ValueError, match="every project"):
        unshare_note(layout, GENERIC_SLUG, generic_note.name, "work")

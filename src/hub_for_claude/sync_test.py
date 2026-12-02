import os

from hub_for_claude.sync import INDEX_NAME, points_into_bank, share_note, sync_all, unshare_note
from hub_for_claude.conftest import make_note

SLUG = "-home-test"


def test_unflagged_notes_never_leave_their_account(layout, write_note):
    write_note("work", SLUG, "feedback_work.md", make_note("work-note"))
    sync_all(layout)
    assert not (layout.bank_dir(SLUG) / "feedback_work.md").exists()
    assert not (layout.memory_dir("personal", SLUG) / "feedback_work.md").exists()


def test_flagged_note_moves_to_bank_and_links_in_both_accounts(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    assert (layout.bank_dir(SLUG) / "feedback_style.md").is_file()
    for account in ("work", "personal"):
        link = layout.memory_dir(account, SLUG) / "feedback_style.md"
        assert points_into_bank(layout, link)


def test_second_run_changes_nothing(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    report = sync_all(layout)
    assert report.changes == []
    assert report.warnings == []


def test_index_section_lists_shared_notes_in_both_accounts(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", "keep it flat", "shared"))
    sync_all(layout)
    for account in ("work", "personal"):
        index = (layout.memory_dir(account, SLUG) / INDEX_NAME).read_text()
        assert "## Shared (both accounts)" in index
        assert "[style](feedback_style.md) - keep it flat" in index


def test_existing_local_index_line_and_heading_are_replaced(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    write_note("work", SLUG, "feedback_other.md", make_note("other"))
    index = layout.memory_dir("work", SLUG) / INDEX_NAME
    index.write_text(
        "# Memory\n\n## Style\n[a](feedback_style.md) - old\n\n## Other\n[b](feedback_other.md) - keep\n"
    )
    sync_all(layout)
    text = index.read_text()
    assert text.count("feedback_style.md") == 1
    assert "## Style" not in text
    assert "[b](feedback_other.md) - keep" in text


def test_lines_appended_after_the_section_survive_a_rewrite(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    index = layout.memory_dir("work", SLUG) / INDEX_NAME
    index.write_text(index.read_text() + "- [new](project_new.md) - added by claude\n")
    sync_all(layout)
    assert "- [new](project_new.md) - added by claude" in index.read_text()


def test_note_flagged_in_the_second_account_also_shares(layout, write_note):
    write_note("personal", SLUG, "feedback_git.md", make_note("git", scope="shared"))
    sync_all(layout)
    assert points_into_bank(layout, layout.memory_dir("work", SLUG) / "feedback_git.md")


def test_differing_older_local_copy_is_kept_as_conflict(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    bank_note = layout.bank_dir(SLUG) / "feedback_style.md"
    (layout.memory_dir("personal", SLUG) / "feedback_style.md").unlink()
    local = write_note("personal", SLUG, "feedback_style.md", make_note("style v2", scope="shared"))
    os.utime(local, ns=(1, 1))
    report = sync_all(layout)
    assert (layout.bank_dir(SLUG) / "feedback_style.from-personal.md").is_file()
    assert "style v2" not in bank_note.read_text()
    assert report.warnings


def test_newer_local_copy_replaces_bank_copy(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    link = layout.memory_dir("work", SLUG) / "feedback_style.md"
    link.unlink()
    write_note("work", SLUG, "feedback_style.md", make_note("style edited", scope="shared"))
    sync_all(layout)
    assert "style edited" in (layout.bank_dir(SLUG) / "feedback_style.md").read_text()
    assert points_into_bank(layout, link)


def test_dangling_link_is_removed(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    (layout.bank_dir(SLUG) / "feedback_style.md").unlink()
    sync_all(layout)
    assert not (layout.memory_dir("personal", SLUG) / "feedback_style.md").is_symlink()
    index = (layout.memory_dir("personal", SLUG) / INDEX_NAME).read_text()
    assert "feedback_style.md" not in index


def test_share_and_unshare_round_trip(layout, write_note):
    original = make_note("style")
    write_note("work", SLUG, "feedback_style.md", original)
    share_note(layout, "work", SLUG, "feedback_style.md")
    assert points_into_bank(layout, layout.memory_dir("personal", SLUG) / "feedback_style.md")
    unshare_note(layout, SLUG, "feedback_style.md", "work")
    restored = layout.memory_dir("work", SLUG) / "feedback_style.md"
    assert restored.read_text() == original
    assert not restored.is_symlink()
    assert not (layout.memory_dir("personal", SLUG) / "feedback_style.md").exists()
    assert not (layout.bank_dir(SLUG) / "feedback_style.md").exists()


def test_bank_changes_are_committed(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    import subprocess

    log = subprocess.run(
        ["git", "-C", str(layout.bank_root), "log", "--oneline"], capture_output=True, text=True
    )
    assert "sync" in log.stdout


def test_writing_through_a_link_edits_the_bank_copy(layout, write_note):
    write_note("work", SLUG, "feedback_style.md", make_note("style", scope="shared"))
    sync_all(layout)
    write_note("personal", SLUG, "feedback_style.md", make_note("style via link", scope="shared"))
    assert "style via link" in (layout.bank_dir(SLUG) / "feedback_style.md").read_text()
    assert points_into_bank(layout, layout.memory_dir("personal", SLUG) / "feedback_style.md")


def test_sync_leaves_indexes_untouched_when_nothing_is_shared(layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    index = layout.memory_dir("work", SLUG) / INDEX_NAME
    original = "# Memory\n\n- [a](feedback_a.md) - keep   \n\n\n"
    index.write_text(original)
    report = sync_all(layout)
    assert index.read_text() == original
    assert report.changes == []

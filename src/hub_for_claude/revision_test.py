import os

from hub_for_claude.conftest import make_note
from hub_for_claude.revision import revision

SLUG = "-home-test"


def test_revision_is_stable_while_nothing_changes(layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    assert revision(layout) == revision(layout)


def test_revision_changes_when_a_note_is_added_edited_or_removed(layout, write_note):
    empty = revision(layout)
    path = write_note("work", SLUG, "feedback_a.md", make_note("a"))
    added = revision(layout)
    os.utime(path, ns=(1, 1))
    edited = revision(layout)
    path.unlink()
    assert len({empty, added, edited}) == 3
    assert revision(layout) != edited


def test_revision_changes_when_the_index_or_a_shared_note_changes(layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    before = revision(layout)
    write_note("work", SLUG, "MEMORY.md", "- [a](feedback_a.md)\n")
    indexed = revision(layout)
    shared = layout.bank_dir(SLUG)
    shared.mkdir(parents=True)
    (shared / "feedback_s.md").write_text(make_note("s"))
    assert len({before, indexed, revision(layout)}) == 3


def test_revision_changes_when_settings_or_skills_change(layout):
    before = revision(layout)
    (layout.account_dir("work") / "settings.json").write_text("{}")
    settings = revision(layout)
    skill = layout.claude_root / "shared" / "skills" / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("demo")
    assert len({before, settings, revision(layout)}) == 3


def test_revision_ignores_session_transcripts(layout, write_note):
    write_note("work", SLUG, "feedback_a.md", make_note("a"))
    before = revision(layout)
    (layout.account_dir("work") / "projects" / SLUG / "session.jsonl").write_text("{}")
    assert revision(layout) == before

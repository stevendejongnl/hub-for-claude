import pytest

from hub_for_claude.notes import (
    is_shared_text,
    parse_text,
    set_scope_in_text,
    type_of,
)
from hub_for_claude.conftest import make_note


def test_parse_reads_front_matter_and_body():
    parsed = parse_text(make_note("alpha", "first"))
    assert parsed.valid
    assert parsed.front_matter["name"] == "alpha"
    assert parsed.body.strip() == "Body of alpha."


def test_parse_without_front_matter_is_invalid():
    parsed = parse_text("just text")
    assert not parsed.valid
    assert parsed.body == "just text"


def test_parse_broken_yaml_is_invalid():
    parsed = parse_text("---\nname: [unclosed\n---\nbody\n")
    assert not parsed.valid


def test_set_scope_adds_line_inside_metadata_only():
    original = make_note("alpha")
    updated = set_scope_in_text(original, "shared")
    assert is_shared_text(updated)
    assert updated.replace("  scope: shared\n", "") == original


def test_set_scope_replaces_existing_value():
    updated = set_scope_in_text(make_note("alpha", scope="work"), "shared")
    assert updated.count("scope:") == 1
    assert is_shared_text(updated)


def test_remove_scope_restores_original():
    original = make_note("alpha")
    assert set_scope_in_text(set_scope_in_text(original, "shared"), None) == original


def test_set_scope_creates_metadata_block_when_missing():
    text = "---\nname: x\ndescription: y\n---\nbody\n"
    updated = set_scope_in_text(text, "shared")
    assert is_shared_text(updated)
    assert updated.endswith("---\nbody\n")


def test_set_scope_handles_metadata_with_trailing_space():
    text = "---\nname: x\nmetadata: \n  type: user\n---\nbody\n"
    assert is_shared_text(set_scope_in_text(text, "shared"))


def test_set_scope_rejects_text_without_front_matter():
    with pytest.raises(ValueError):
        set_scope_in_text("no front matter", "shared")


def test_type_falls_back_to_filename_prefix():
    assert type_of({}, "feedback_x.md") == "feedback"
    assert type_of({}, "odd-name.md") == "other"
    assert type_of({"metadata": {"type": "project"}}, "x.md") == "project"

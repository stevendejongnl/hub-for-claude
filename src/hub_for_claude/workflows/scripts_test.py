from hub_for_claude.workflows.conftest import sample
from hub_for_claude.workflows.scripts import read_script, script_meta


def test_reads_name_description_and_phases_from_the_meta_literal():
    meta = script_meta(sample("script.js").read_text())
    assert meta["name"] == "shop-audit"
    assert meta["description"] == "Audit the shop and verify each finding"
    assert meta["phases"] == [{"title": "Audit", "detail": "one auditor per area"}, {"title": "Verify", "detail": ""}]


def test_a_script_without_meta_gives_none():
    assert script_meta("phase('x')") is None
    assert script_meta("") is None


def test_finds_the_script_by_run_id(tmp_path):
    folder = tmp_path / "workflows" / "scripts"
    folder.mkdir(parents=True)
    (folder / "shop-audit-wf_1.js").write_text("x")
    assert read_script(tmp_path, "wf_1") == "x"
    assert read_script(tmp_path, "wf_2") == ""

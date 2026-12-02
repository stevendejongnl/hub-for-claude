import pytest
from starlette.testclient import TestClient

from claude_hub import skills
from claude_hub.server import create_app
from claude_hub.conftest import make_note

SLUG = "-home-test"
HEADERS = {"X-Requested-With": "claude-hub"}


@pytest.fixture
def client(layout, tmp_path):
    return TestClient(create_app(layout, tmp_path / "trash", {"testserver"}))


def reference(filename, account="work"):
    return {"account": account, "slug": SLUG, "filename": filename}


def test_skill_name_from_text():
    assert skills.skill_name_from("Feedback: Run tests first!") == "feedback-run-tests-first"


def test_preview_joins_note_bodies_without_note_front_matter(layout, write_note):
    write_note("work", SLUG, "a.md", make_note("a"))
    write_note("work", SLUG, "b.md", make_note("b"))
    references = [("work", SLUG, "a.md"), ("work", SLUG, "b.md")]
    preview = skills.preview_skill(layout, "work", "my-skill", "Use when testing", references)
    assert preview["text"].startswith("---\nname: my-skill\ndescription: Use when testing\n---\n")
    assert "## a\n" in preview["text"] and "## b\n" in preview["text"]
    assert "metadata:" not in preview["text"]
    assert preview["exists"] is False


def test_create_writes_skill_and_keeps_notes(client, layout, write_note):
    note = write_note("work", SLUG, "a.md", make_note("a"))
    before = note.read_text(encoding="utf-8")
    body = {"account": "work", "name": "my-skill", "description": "Use when testing", "notes": [reference("a.md")]}
    preview = client.post("/api/skill/preview", json=body, headers=HEADERS).json()
    created = client.post(
        "/api/skill", json={"account": "work", "name": "my-skill", "text": preview["text"]}, headers=HEADERS
    )
    assert created.status_code == 200
    written = layout.account_dir("work") / "skills" / "my-skill" / "SKILL.md"
    assert written.read_text(encoding="utf-8") == preview["text"]
    assert note.read_text(encoding="utf-8") == before


def test_create_refuses_to_overwrite(client, layout, write_note):
    write_note("work", SLUG, "a.md", make_note("a"))
    text = "---\nname: my-skill\ndescription: Use it\n---\nBody\n"
    payload = {"account": "work", "name": "my-skill", "text": text}
    first = client.post("/api/skill", json=payload, headers=HEADERS)
    second = client.post("/api/skill", json=payload, headers=HEADERS)
    assert (first.status_code, second.status_code) == (200, 400)


@pytest.mark.parametrize("name", ["Bad Name", "../escape", "a/b", ""])
def test_create_refuses_bad_names(client, name):
    text = f"---\nname: {name}\ndescription: Use it\n---\nBody\n"
    response = client.post("/api/skill", json={"account": "work", "name": name, "text": text}, headers=HEADERS)
    assert response.status_code == 400


def test_create_needs_a_description_and_matching_name(client):
    no_description = "---\nname: my-skill\ndescription: ''\n---\nBody\n"
    other_name = "---\nname: other\ndescription: Use it\n---\nBody\n"
    for text in (no_description, other_name):
        payload = {"account": "work", "name": "my-skill", "text": text}
        assert client.post("/api/skill", json=payload, headers=HEADERS).status_code == 400


def test_preview_warns_when_skills_folder_is_shared_and_on_work_terms(layout, write_note, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config" / "claude-hub").mkdir(parents=True)
    (tmp_path / "config" / "claude-hub" / "work-terms.txt").write_text("acme\n", encoding="utf-8")
    shared = tmp_path / "shared-skills"
    shared.mkdir()
    for account in ("work", "personal"):
        (layout.account_dir(account) / "skills").symlink_to(shared)
    write_note("work", SLUG, "a.md", make_note("a").replace("Body of a.", "About Acme."))
    preview = skills.preview_skill(layout, "work", "my-skill", "Use it", [("work", SLUG, "a.md")])
    assert preview["shared_with"] == ["personal"]
    assert preview["term_hits"] == ["acme"]


def test_preview_has_a_prompt_with_note_paths_and_target(layout, write_note):
    note = write_note("work", SLUG, "a.md", make_note("a"))
    preview = skills.preview_skill(layout, "work", "my-skill", "Use when testing", [("work", SLUG, "a.md")])
    assert str(note) in preview["prompt"]
    assert preview["path"] in preview["prompt"]
    assert "wait for my approval" in preview["prompt"]

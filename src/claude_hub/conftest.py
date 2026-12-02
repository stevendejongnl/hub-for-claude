import pytest

from claude_hub.sync import Layout

NOTE_TEMPLATE = """---
name: {name}
description: "{description}"
metadata:
  node_type: memory
  type: feedback
{extra}---

Body of {name}.
"""


def make_note(name, description="a note", scope=None):
    extra = f"  scope: {scope}\n" if scope else ""
    return NOTE_TEMPLATE.format(name=name, description=description, extra=extra)


@pytest.fixture
def layout(tmp_path):
    claude_root = tmp_path / "claude"
    for account in ("work", "personal"):
        (claude_root / "accounts" / account / "projects").mkdir(parents=True)
    return Layout(claude_root)


@pytest.fixture
def write_note(layout):
    def write(account, slug, filename, text):
        directory = layout.memory_dir(account, slug)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / filename
        path.write_text(text, encoding="utf-8")
        return path

    return write


@pytest.fixture(autouse=True)
def no_update_check(monkeypatch):
    """Tests never talk to GitHub."""
    monkeypatch.setenv("CLAUDE_HUB_NO_UPDATE_CHECK", "1")


@pytest.fixture(autouse=True)
def own_configuration(monkeypatch, tmp_path):
    """Tests never read the configuration of the person who runs them."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "configuration"))

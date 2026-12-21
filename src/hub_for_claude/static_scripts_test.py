"""The page loads its scripts as plain scripts, so they share one global scope. A name declared twice
silently replaces the first one, and the page breaks in a place far from the cause."""

import re
from collections import Counter
from pathlib import Path

STATIC = Path(__file__).parent / "static"
TOP_LEVEL_NAME = re.compile(
    r"^(?:async\s+)?(?:function\s*\*?\s*|const\s+|let\s+|var\s+|class\s+)([A-Za-z_$][\w$]*)", re.MULTILINE
)


def page_scripts():
    page = (STATIC / "index.html").read_text()
    return [STATIC / name for name in re.findall(r'<script src="/static/([\w.-]+\.js)"', page)]


def top_level_names(path):
    return TOP_LEVEL_NAME.findall(path.read_text())


def test_the_page_loads_the_ide_script_after_the_workflows_script():
    names = [path.name for path in page_scripts()]

    assert names.index("workflows-ide.js") > names.index("workflows.js")


def test_no_two_page_scripts_declare_the_same_top_level_name():
    counts = Counter(name for path in page_scripts() for name in set(top_level_names(path)))

    assert [name for name, count in counts.items() if count > 1] == []


def test_the_name_check_finds_a_declared_function(tmp_path):
    script = tmp_path / "sample.js"
    script.write_text("function renderTerminal(workspace) {}\nconst IDE_POLL_MS = 1500;\n  function inner() {}\n")

    assert top_level_names(script) == ["renderTerminal", "IDE_POLL_MS"]


def test_the_session_tab_choice_is_kept_on_the_sessions_page_only():
    script = (STATIC / "session-tabs.js").read_text()

    assert 'querySelector("#workflows-view .wf-page")' in script

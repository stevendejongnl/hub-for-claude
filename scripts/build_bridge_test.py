import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parent / "build_bridge.py"
specification = importlib.util.spec_from_file_location("build_bridge", SCRIPT)
script = importlib.util.module_from_spec(specification)
specification.loader.exec_module(script)

PROJECT = Path(__file__).parents[1] / "pyproject.toml"


def test_the_bridge_is_the_same_project_under_the_old_name():
    original = PROJECT.read_text(encoding="utf-8").splitlines()
    bridge = script.bridge_project(PROJECT.read_text(encoding="utf-8")).splitlines()
    changed = [(old, new) for old, new in zip(original, bridge) if old != new]
    assert len(original) == len(bridge)
    assert changed == [('name = "hub-for-claude"', 'name = "claude-hub"')]


def test_a_project_without_the_new_name_is_refused():
    try:
        script.bridge_project('[project]\nname = "other"\n')
    except SystemExit:
        return
    raise AssertionError("expected a refusal")

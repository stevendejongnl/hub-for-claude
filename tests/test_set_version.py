import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "set_version.py"
specification = importlib.util.spec_from_file_location("set_version", SCRIPT)
script = importlib.util.module_from_spec(specification)
specification.loader.exec_module(script)


def test_version_is_written_to_the_project_and_the_install_url(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.1.1"\n')
    (tmp_path / "README.md").write_text("x/releases/download/v0.1.0/claude_hub-0.1.0-py3-none-any.whl\n")
    script.set_version("0.2.0", tmp_path)
    assert 'version = "0.2.0"' in (tmp_path / "pyproject.toml").read_text()
    assert "v0.2.0/claude_hub-0.2.0-py3" in (tmp_path / "README.md").read_text()

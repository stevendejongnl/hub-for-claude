"""Build the wheel under the old name claude-hub, next to the normal wheel.

An install from before the rename (0.5.0 and older) only accepts a release wheel named claude_hub-*.whl, and its
package manager knows it as claude-hub. This wheel holds the same code under that name, so that the update button
of such an install keeps working. Every release needs it for as long as such installs exist.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NAME_LINE = 'name = "hub-for-claude"\n'
OLD_NAME_LINE = 'name = "claude-hub"\n'
SOURCES = ("pyproject.toml", "README.md", "LICENSE", "src")


def bridge_project(text):
    if NAME_LINE not in text:
        sys.exit("pyproject.toml does not name the project hub-for-claude")
    return text.replace(NAME_LINE, OLD_NAME_LINE, 1)


def copy_sources(root, directory):
    for name in SOURCES:
        source = root / name
        if source.is_dir():
            shutil.copytree(source, directory / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy(source, directory / name)


def build_bridge(root, output):
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        copy_sources(root, directory)
        project = directory / "pyproject.toml"
        project.write_text(bridge_project(project.read_text(encoding="utf-8")), encoding="utf-8")
        subprocess.run(["uv", "build", "--wheel", "--out-dir", str(output), str(directory)], check=True)


if __name__ == "__main__":
    build_bridge(Path.cwd(), Path.cwd() / "dist")

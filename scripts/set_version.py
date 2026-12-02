"""Write the version of the next release into pyproject.toml and into the install URL in the README."""

import re
import sys
from pathlib import Path

PROJECT_VERSION = re.compile(r'^version = ".*"$', re.MULTILINE)
README_WHEEL = re.compile(r"releases/download/v\d+\.\d+\.\d+/hub_for_claude-\d+\.\d+\.\d+-")


def replace_in(path, pattern, replacement):
    text, count = pattern.subn(replacement, path.read_text(encoding="utf-8"), count=1)
    if not count:
        sys.exit(f"no version found in {path}")
    path.write_text(text, encoding="utf-8")


def set_version(version, root=Path(".")):
    replace_in(root / "pyproject.toml", PROJECT_VERSION, f'version = "{version}"')
    replace_in(root / "README.md", README_WHEEL, f"releases/download/v{version}/hub_for_claude-{version}-")


if __name__ == "__main__":
    set_version(sys.argv[1])

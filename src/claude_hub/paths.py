"""Turn a Claude project folder name (a slug) back into the directory it came from."""

import os
import re
from pathlib import Path


def sanitize(name):
    return re.sub(r"[^A-Za-z0-9]", "-", name)


def child_directories(path):
    try:
        return [entry for entry in os.scandir(path) if entry.is_dir()]
    except OSError:
        return []


def slug_directory(slug, root=Path("/"), built=""):
    """Find the directory whose sanitized path equals the slug, or None."""
    for entry in child_directories(root):
        candidate = f"{built}-{sanitize(entry.name)}"
        if candidate == slug:
            return Path(entry.path)
        if slug.startswith(candidate + "-"):
            found = slug_directory(slug, Path(entry.path), candidate)
            if found:
                return found
    return None

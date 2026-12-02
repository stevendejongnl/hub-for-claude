"""Keep installs from before the rename to Hub for Claude working.

The project was called claude-hub. Old environment variables, folders, commands and request headers still count.
Every function takes the environment and the home folder as arguments. Only move_old_folders changes anything.
"""

import os
from pathlib import Path

NAME = "hub-for-claude"
OLD_NAME = "claude-hub"
ENVIRONMENT_PREFIX = "HUB_FOR_CLAUDE_"
OLD_ENVIRONMENT_PREFIX = "CLAUDE_HUB_"
BASE_DEFAULTS = {"CONFIG": ".config", "DATA": ".local/share", "CACHE": ".cache", "STATE": ".local/state"}


def environment(name, variables=os.environ):
    return variables.get(ENVIRONMENT_PREFIX + name) or variables.get(OLD_ENVIRONMENT_PREFIX + name)


def base_directory(kind, variables=os.environ, home=None):
    """The XDG base folder of one kind: CONFIG, DATA, CACHE or STATE."""
    configured = variables.get(f"XDG_{kind}_HOME")
    return Path(configured) if configured else (home or Path.home()) / BASE_DEFAULTS[kind]


def own_directory(base):
    """The folder of this program under base: the old one for as long as only the old one exists."""
    new, old = base / NAME, base / OLD_NAME
    return old if old.is_dir() and not new.exists() else new


def folder(kind, variables=os.environ, home=None):
    return own_directory(base_directory(kind, variables, home))


def in_use(directory):
    """True while an app window runs on the browser profile in this folder."""
    return os.path.lexists(directory / "window-profile" / "SingletonLock")


def move_folder(base):
    """Give the folder of the old name the new name. Leave it when that is not safe now."""
    old = base / OLD_NAME
    if own_directory(base) != old or in_use(old):
        return
    try:
        old.rename(base / NAME)
    except OSError:
        return


def move_old_folders(variables=os.environ, home=None):
    for kind in BASE_DEFAULTS:
        move_folder(base_directory(kind, variables, home))

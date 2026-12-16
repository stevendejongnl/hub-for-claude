"""Find out whether a newer release exists on GitHub, and install it when the user asks.

The only network traffic of this module is a request to the GitHub API for the latest release of this project
and, after a click on "Update now", the download of that release's wheel. No user data is sent. Set
HUB_FOR_CLAUDE_NO_UPDATE_CHECK=1 to turn the check off. The update button refuses to run for a source checkout.
"""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

from hub_for_claude import legacy

REPOSITORY = "stevendejongnl/hub-for-claude"
PROJECT_URL_PREFIX = f"https://github.com/{REPOSITORY}/"
CONNECTORS_URL = "https://claude.ai/settings/connectors"
LATEST_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
ISSUES_URL = f"https://github.com/{REPOSITORY}/issues"
DOWNLOAD_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
CACHE_SECONDS = 6 * 3600
MAXIMUM_WHEEL_BYTES = 20 * 1024 * 1024
# An install from before the rename has the distribution name claude-hub. A release has a wheel for each name.
DISTRIBUTIONS = (legacy.NAME, legacy.OLD_NAME)
WHEEL_PATTERN = re.compile(r"^(hub_for_claude|claude_hub)-(\d+(?:\.\d+)*)-py3-none-any\.whl$")
USER_AGENT = "hub-for-claude-update-check"


def installed_distribution(find=metadata.distribution):
    """The installed package, under the new name or the old one. None when the code is not installed."""
    for name in DISTRIBUTIONS:
        try:
            return find(name)
        except metadata.PackageNotFoundError:
            continue
    return None


def distribution_name(find=metadata.distribution):
    installed = installed_distribution(find)
    return installed.metadata["Name"] if installed else legacy.NAME


def current_version(find=metadata.distribution):
    installed = installed_distribution(find)
    return installed.version if installed else "0.0.0"


def version_tuple(text):
    numbers = re.findall(r"\d+", str(text).split("-")[0].split("+")[0])
    return tuple(int(number) for number in numbers)


def is_newer(candidate, installed):
    return version_tuple(candidate) > version_tuple(installed)


def checking_enabled(variables):
    return not legacy.environment("NO_UPDATE_CHECK", variables)


def fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def wheel_asset(assets, distribution):
    """The wheel with the name of the installed package, so that the installer replaces this install."""
    prefix = distribution.replace("-", "_") + "-"
    for asset in assets:
        name = asset.get("name", "")
        if WHEEL_PATTERN.match(name) and name.startswith(prefix):
            return asset
    return None


def release_summary(payload, distribution=None):
    asset = wheel_asset(payload.get("assets", []), distribution or distribution_name())
    digest = (asset or {}).get("digest") or ""
    return {
        "version": str(payload.get("tag_name", "")).lstrip("v"),
        "page": payload.get("html_url", ""),
        "notes": str(payload.get("body") or "")[:2000],
        "wheel_name": (asset or {}).get("name", ""),
        "wheel_url": (asset or {}).get("browser_download_url", ""),
        "wheel_sha256": digest.removeprefix("sha256:") if digest.startswith("sha256:") else "",
    }


def run_install(command):
    result = subprocess.run(command, capture_output=True, text=True, timeout=300, check=False)
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        raise ValueError("the installer failed: " + " ".join(tail))


@dataclass
class Updater:
    """What an update needs from outside this module, and the last answer of GitHub. Tests pass their own."""

    variables: Mapping = field(default_factory=lambda: os.environ)
    fetch: Callable = fetch_json
    open_url: Callable = urllib.request.urlopen
    install: Callable = run_install
    find: Callable = metadata.distribution
    prefix: str = sys.prefix
    release: dict | None = None
    checked: float = 0.0


def offline():
    """An updater that never talks to GitHub."""
    return Updater(variables={legacy.ENVIRONMENT_PREFIX + "NO_UPDATE_CHECK": "1"})


def latest_release(updater, force=False):
    """The latest release, or None when the check is off or GitHub cannot be reached."""
    if not checking_enabled(updater.variables):
        return None
    if not force and updater.release and time.monotonic() - updater.checked < CACHE_SECONDS:
        return updater.release
    try:
        release = release_summary(updater.fetch(LATEST_URL), distribution_name(updater.find))
    except (OSError, ValueError):
        return updater.release
    updater.release, updater.checked = release, time.monotonic()
    return release


def installer_kind(updater):
    """How this copy was installed: uv, pipx, pip, or source (a checkout, which the hub never updates)."""
    prefix = Path(updater.prefix).as_posix()
    installed = installed_distribution(updater.find)
    if installed is None:
        return "source"
    direct = installed.read_text("direct_url.json")
    if direct and '"editable": true' in direct.replace('":true', '": true'):
        return "source"
    if "/uv/tools/" in prefix:
        return "uv"
    if "/pipx/venvs/" in prefix:
        return "pipx"
    return "pip"


def about(updater):
    release = latest_release(updater)
    installed = current_version(updater.find)
    newer = bool(release) and is_newer(release["version"], installed)
    return {
        "version": installed,
        "python": platform.python_version(),
        "system": platform.system(),
        "issues_url": ISSUES_URL,
        "checking": checking_enabled(updater.variables),
        "installer": installer_kind(updater),
        "update": release if newer else None,
    }


def install_command(kind, wheel):
    if kind == "uv":
        return ["uv", "tool", "install", "--force", str(wheel)]
    if kind == "pipx":
        return ["pipx", "install", "--force", str(wheel)]
    if kind == "pip":
        return [sys.executable, "-m", "pip", "install", "--upgrade", str(wheel)]
    raise ValueError("this copy runs from a source checkout: update it with git pull")


def trusted_download_url(url):
    match = re.match(r"^https://([^/]+)/", url)
    return bool(match) and match.group(1) in DOWNLOAD_HOSTS


def download_wheel(release, directory, open_url):
    if not WHEEL_PATTERN.match(release["wheel_name"]) or not trusted_download_url(release["wheel_url"]):
        raise ValueError("the release has no wheel that can be installed")
    if not release["wheel_sha256"]:
        raise ValueError("the release has no checksum, so the update was not installed")
    target = Path(directory) / release["wheel_name"]
    request = urllib.request.Request(release["wheel_url"], headers={"User-Agent": USER_AGENT})
    with open_url(request, timeout=30) as response:
        data = response.read(MAXIMUM_WHEEL_BYTES + 1)
    if len(data) > MAXIMUM_WHEEL_BYTES:
        raise ValueError("the wheel is larger than expected")
    if hashlib.sha256(data).hexdigest() != release["wheel_sha256"]:
        raise ValueError("the download does not match the published checksum")
    target.write_bytes(data)
    return target


def apply_update(updater):
    release = latest_release(updater, force=True)
    if not release or not is_newer(release["version"], current_version(updater.find)):
        raise ValueError("there is no newer release")
    kind = installer_kind(updater)
    install_command(kind, "check")
    with tempfile.TemporaryDirectory() as directory:
        wheel = download_wheel(release, directory, updater.open_url)
        updater.install(install_command(kind, wheel))
    updater.release, updater.checked = None, 0.0
    return release["version"]

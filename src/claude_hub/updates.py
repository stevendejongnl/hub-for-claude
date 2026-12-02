"""Find out whether a newer release exists on GitHub, and install it when the user asks.

The only network traffic of this module is a request to the GitHub API for the latest release of this project
and, after a click on "Update now", the download of that release's wheel. No user data is sent. Set
CLAUDE_HUB_NO_UPDATE_CHECK=1 to turn the check off. The update button refuses to run for a source checkout.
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
from importlib import metadata
from pathlib import Path

REPOSITORY = "stevendejongnl/claude-hub"
PROJECT_URL_PREFIX = f"https://github.com/{REPOSITORY}/"
CONNECTORS_URL = "https://claude.ai/settings/connectors"
LATEST_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
ISSUES_URL = f"https://github.com/{REPOSITORY}/issues"
DOWNLOAD_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
CACHE_SECONDS = 6 * 3600
MAXIMUM_WHEEL_BYTES = 20 * 1024 * 1024
WHEEL_PATTERN = re.compile(r"^claude_hub-(\d+(?:\.\d+)*)-py3-none-any\.whl$")
USER_AGENT = "claude-hub-update-check"

cache = {"checked": 0.0, "release": None}


def current_version():
    try:
        return metadata.version("claude-hub")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def version_tuple(text):
    numbers = re.findall(r"\d+", str(text).split("-")[0].split("+")[0])
    return tuple(int(number) for number in numbers)


def is_newer(candidate, installed):
    return version_tuple(candidate) > version_tuple(installed)


def checking_enabled():
    return not os.environ.get("CLAUDE_HUB_NO_UPDATE_CHECK")


def fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def wheel_asset(assets):
    for asset in assets:
        if WHEEL_PATTERN.match(asset.get("name", "")):
            return asset
    return None


def release_summary(payload):
    asset = wheel_asset(payload.get("assets", []))
    digest = (asset or {}).get("digest") or ""
    return {
        "version": str(payload.get("tag_name", "")).lstrip("v"),
        "page": payload.get("html_url", ""),
        "notes": str(payload.get("body") or "")[:2000],
        "wheel_name": (asset or {}).get("name", ""),
        "wheel_url": (asset or {}).get("browser_download_url", ""),
        "wheel_sha256": digest.removeprefix("sha256:") if digest.startswith("sha256:") else "",
    }


def latest_release(force=False, fetch=None):
    """The latest release, or None when the check is off or GitHub cannot be reached."""
    if not checking_enabled():
        return None
    if not force and cache["release"] and time.monotonic() - cache["checked"] < CACHE_SECONDS:
        return cache["release"]
    try:
        release = release_summary((fetch or fetch_json)(LATEST_URL))
    except (OSError, ValueError):
        return cache["release"]
    cache.update(checked=time.monotonic(), release=release)
    return release


def installer_kind():
    """How this copy was installed: uv, pipx, pip, or source (a checkout, which the hub never updates)."""
    prefix = Path(sys.prefix).as_posix()
    try:
        direct = metadata.distribution("claude-hub").read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return "source"
    if direct and '"editable": true' in direct.replace('":true', '": true'):
        return "source"
    if "/uv/tools/" in prefix:
        return "uv"
    if "/pipx/venvs/" in prefix:
        return "pipx"
    return "pip"


def about():
    release = latest_release()
    newer = bool(release) and is_newer(release["version"], current_version())
    return {
        "version": current_version(),
        "python": platform.python_version(),
        "system": platform.system(),
        "issues_url": ISSUES_URL,
        "checking": checking_enabled(),
        "installer": installer_kind(),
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


def download_wheel(release, directory):
    if not WHEEL_PATTERN.match(release["wheel_name"]) or not trusted_download_url(release["wheel_url"]):
        raise ValueError("the release has no wheel that can be installed")
    if not release["wheel_sha256"]:
        raise ValueError("the release has no checksum, so the update was not installed")
    target = Path(directory) / release["wheel_name"]
    request = urllib.request.Request(release["wheel_url"], headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(MAXIMUM_WHEEL_BYTES + 1)
    if len(data) > MAXIMUM_WHEEL_BYTES:
        raise ValueError("the wheel is larger than expected")
    if hashlib.sha256(data).hexdigest() != release["wheel_sha256"]:
        raise ValueError("the download does not match the published checksum")
    target.write_bytes(data)
    return target


def run_install(command):
    result = subprocess.run(command, capture_output=True, text=True, timeout=300, check=False)
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        raise ValueError("the installer failed: " + " ".join(tail))


def apply_update(install=run_install, download=download_wheel):
    release = latest_release(force=True)
    if not release or not is_newer(release["version"], current_version()):
        raise ValueError("there is no newer release")
    kind = installer_kind()
    command_for = lambda wheel: install_command(kind, wheel)  # noqa: E731
    command_for("check")
    with tempfile.TemporaryDirectory() as directory:
        wheel = download(release, directory)
        install(command_for(wheel))
    cache.update(checked=0.0, release=None)
    return release["version"]

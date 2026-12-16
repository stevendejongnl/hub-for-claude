import hashlib
from importlib import metadata
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from hub_for_claude import updates
from hub_for_claude.server import create_app

HEADERS = {"X-Requested-With": "hub-for-claude"}
WHEEL = b"wheel"
CHECKSUM = "sha256:" + hashlib.sha256(WHEEL).hexdigest()


def asset(name, digest):
    return {"name": name, "digest": digest, "browser_download_url": f"https://github.com/x/y/releases/download/{name}"}


def payload(version="0.2.0", digest=CHECKSUM):
    wheels = [asset(f"{prefix}-{version}-py3-none-any.whl", digest) for prefix in ("claude_hub", "hub_for_claude")]
    return {
        "tag_name": f"v{version}",
        "html_url": "https://github.com/x/y/releases/tag/v" + version,
        "body": "notes",
        "assets": [{"name": "other.txt"}, *wheels],
    }


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def read(self, size=-1):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def package(installed_name, version="0.2.0"):
    """A stand-in for importlib.metadata.distribution on a computer with one installed package."""

    def find(name):
        if name != installed_name:
            raise metadata.PackageNotFoundError(name)
        return SimpleNamespace(metadata={"Name": name}, version=version, read_text=lambda filename: None)

    return find


def updater(release="99.0.0", name="hub-for-claude", installed=None):
    installed = installed if installed is not None else []
    return updates.Updater(
        variables={},
        fetch=lambda url: payload(release),
        find=package(name),
        prefix="/home/x/uv/tools/hub",
        open_url=lambda request, timeout: FakeResponse(WHEEL),
        install=installed.append,
    )


def test_version_comparison():
    assert updates.is_newer("0.10.0", "0.9.9")
    assert updates.is_newer("1.0", "0.9.9")
    assert not updates.is_newer("0.1.0", "0.1.0")
    assert not updates.is_newer("0.1.0", "0.1.1")


@pytest.mark.parametrize(
    "installed, wheel",
    [
        ("claude-hub", "claude_hub-0.2.0-py3-none-any.whl"),
        ("hub-for-claude", "hub_for_claude-0.2.0-py3-none-any.whl"),
    ],
)
def test_an_install_gets_the_wheel_with_its_own_name(installed, wheel):
    summary = updates.release_summary(payload(), installed)
    assert (summary["version"], summary["wheel_name"]) == ("0.2.0", wheel)
    assert "sha256:" + summary["wheel_sha256"] == CHECKSUM


def test_an_install_under_the_old_name_is_recognised():
    assert updates.distribution_name(package("claude-hub")) == "claude-hub"


def test_check_is_off_when_disabled():
    asked = []
    off = updates.Updater(variables={"CLAUDE_HUB_NO_UPDATE_CHECK": "1"}, fetch=asked.append)
    assert updates.latest_release(off) is None
    assert updates.latest_release(updates.offline()) is None
    assert asked == []


def test_unreachable_github_is_not_an_error():
    def broken(url):
        raise OSError("offline")

    assert updates.latest_release(updates.Updater(variables={}, fetch=broken)) is None


def test_the_answer_of_github_is_kept_for_a_while():
    asked = []
    keeper = updates.Updater(variables={}, fetch=lambda url: asked.append(url) or payload(), find=package("claude-hub"))
    assert updates.latest_release(keeper) == updates.latest_release(keeper)
    assert len(asked) == 1


def test_install_commands_and_source_refusal():
    assert updates.install_command("uv", "a.whl") == ["uv", "tool", "install", "--force", "a.whl"]
    assert updates.install_command("pipx", "a.whl")[:2] == ["pipx", "install"]
    with pytest.raises(ValueError):
        updates.install_command("source", "a.whl")


def test_download_refuses_wrong_checksum_and_foreign_hosts(tmp_path):
    def open_url(request, timeout):
        return FakeResponse(WHEEL)

    release = updates.release_summary(payload(digest="sha256:" + "0" * 64), "hub-for-claude")
    with pytest.raises(ValueError, match="checksum"):
        updates.download_wheel(release, tmp_path, open_url)
    release = updates.release_summary(payload(), "hub-for-claude")
    assert updates.download_wheel(release, tmp_path, open_url).read_bytes() == WHEEL
    with pytest.raises(ValueError):
        updates.download_wheel({**release, "wheel_url": "https://evil.example/a.whl"}, tmp_path, open_url)
    with pytest.raises(ValueError, match="no checksum"):
        updates.download_wheel({**release, "wheel_sha256": ""}, tmp_path, open_url)


@pytest.mark.parametrize("name, prefix", [("claude-hub", "claude_hub-"), ("hub-for-claude", "hub_for_claude-")])
def test_apply_update_installs_through_the_detected_installer(name, prefix):
    ran = []
    assert updates.apply_update(updater(name=name, installed=ran)) == "99.0.0"
    assert ran[0][:4] == ["uv", "tool", "install", "--force"]
    assert f"/{prefix}99.0.0-" in ran[0][4]


def test_apply_update_needs_a_newer_release():
    with pytest.raises(ValueError, match="no newer"):
        updates.apply_update(updater(release="0.0.1"))


def test_about_and_update_endpoints(layout, tmp_path):
    ran = []
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}, updater=updater(installed=ran)))
    body = client.get("/api/about").json()
    assert (body["version"], body["installer"], body["update"]["version"]) == ("0.2.0", "uv", "99.0.0")
    assert body["issues_url"].endswith("/issues")
    assert client.post("/api/update", json={}).status_code == 403
    assert client.post("/api/update", json={}, headers=HEADERS).json() == {"installed": "99.0.0"}
    assert len(ran) == 1

import hashlib

import pytest
from starlette.testclient import TestClient

from claude_hub import updates
from claude_hub.server import create_app

HEADERS = {"X-Requested-With": "claude-hub"}


def payload(version="0.2.0", digest="sha256:abc"):
    name = f"claude_hub-{version}-py3-none-any.whl"
    asset = {"name": name, "digest": digest,
             "browser_download_url": f"https://github.com/x/y/releases/download/v{version}/{name}"}
    return {"tag_name": f"v{version}", "html_url": "https://github.com/x/y/releases/tag/v" + version,
            "body": "notes", "assets": [{"name": "other.txt"}, asset]}


@pytest.fixture(autouse=True)
def clean_cache():
    updates.cache.update(checked=0.0, release=None)


def test_version_comparison():
    assert updates.is_newer("0.10.0", "0.9.9")
    assert updates.is_newer("1.0", "0.9.9")
    assert not updates.is_newer("0.1.0", "0.1.0")
    assert not updates.is_newer("0.1.0", "0.1.1")


def test_release_summary_reads_the_wheel_and_checksum():
    summary = updates.release_summary(payload())
    assert summary["version"] == "0.2.0"
    assert summary["wheel_sha256"] == "abc"
    assert summary["wheel_name"] == "claude_hub-0.2.0-py3-none-any.whl"


def test_check_is_off_when_disabled(monkeypatch):
    called = []
    assert updates.latest_release(fetch=lambda url: called.append(url)) is None
    assert called == []
    monkeypatch.delenv("CLAUDE_HUB_NO_UPDATE_CHECK")
    assert updates.latest_release(fetch=lambda url: payload())["version"] == "0.2.0"


def test_unreachable_github_is_not_an_error(monkeypatch):
    monkeypatch.delenv("CLAUDE_HUB_NO_UPDATE_CHECK")

    def broken(url):
        raise OSError("offline")

    assert updates.latest_release(fetch=broken) is None


def test_install_commands_and_source_refusal():
    assert updates.install_command("uv", "a.whl") == ["uv", "tool", "install", "--force", "a.whl"]
    assert updates.install_command("pipx", "a.whl")[:2] == ["pipx", "install"]
    with pytest.raises(ValueError):
        updates.install_command("source", "a.whl")


def test_download_refuses_wrong_checksum_and_foreign_hosts(tmp_path, monkeypatch):
    release = updates.release_summary(payload(digest="sha256:" + "0" * 64))
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: FakeResponse(b"wheel"))
    with pytest.raises(ValueError, match="checksum"):
        updates.download_wheel(release, tmp_path)
    release["wheel_sha256"] = hashlib.sha256(b"wheel").hexdigest()
    assert updates.download_wheel(release, tmp_path).read_bytes() == b"wheel"
    release["wheel_url"] = "https://evil.example/claude_hub-0.2.0-py3-none-any.whl"
    with pytest.raises(ValueError):
        updates.download_wheel(release, tmp_path)
    release["wheel_url"] = payload()["assets"][1]["browser_download_url"]
    release["wheel_sha256"] = ""
    with pytest.raises(ValueError, match="no checksum"):
        updates.download_wheel(release, tmp_path)


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def read(self, size=-1):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_apply_update_installs_through_the_detected_installer(monkeypatch):
    monkeypatch.delenv("CLAUDE_HUB_NO_UPDATE_CHECK")
    monkeypatch.setattr(updates, "fetch_json", lambda url: payload("99.0.0"))
    monkeypatch.setattr(updates, "installer_kind", lambda: "uv")
    ran = []
    version = updates.apply_update(install=ran.append, download=lambda release, directory: "x.whl")
    assert version == "99.0.0"
    assert ran == [["uv", "tool", "install", "--force", "x.whl"]]


def test_apply_update_needs_a_newer_release(monkeypatch):
    monkeypatch.delenv("CLAUDE_HUB_NO_UPDATE_CHECK")
    monkeypatch.setattr(updates, "fetch_json", lambda url: payload("0.0.1"))
    with pytest.raises(ValueError, match="no newer"):
        updates.apply_update(install=lambda command: None, download=lambda release, directory: "x")


def test_about_endpoint_reports_the_version_and_an_update(layout, tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_HUB_NO_UPDATE_CHECK")
    monkeypatch.setattr(updates, "fetch_json", lambda url: payload("99.0.0"))
    client = TestClient(create_app(layout, tmp_path / "trash", {"testserver"}))
    body = client.get("/api/about").json()
    assert body["version"] == updates.current_version()
    assert body["update"]["version"] == "99.0.0"
    assert body["issues_url"].endswith("/issues")
    assert client.post("/api/update", json={}).status_code == 403
    monkeypatch.setattr(updates, "apply_update", lambda: "99.0.0")
    done = client.post("/api/update", json={}, headers=HEADERS)
    assert done.json() == {"installed": "99.0.0"}

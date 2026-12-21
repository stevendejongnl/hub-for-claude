import base64
import json
import io
import os

import pytest

from hub_for_claude.media import (
    MediaError,
    MediaIndex,
    file_path_for,
    is_secret_path,
    kind_of,
    mime_of,
    next_line,
    read_pasted,
    safe_to_open,
    whole_line,
    response_headers,
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
SESSION = "11111111-aaaa-bbbb-cccc-222222222222"


def line(entry):
    return json.dumps(entry, separators=(",", ":")) + "\n"


def user_entry(content, cwd, moment="2026-12-01T10:00:00.000Z"):
    return {"type": "user", "cwd": cwd, "timestamp": moment, "message": {"role": "user", "content": content}}


def tool_entry(name, arguments, cwd, moment="2026-12-01T10:01:00.000Z"):
    block = {"type": "tool_use", "id": "t1", "name": name, "input": arguments}
    return {"type": "assistant", "cwd": cwd, "timestamp": moment, "message": {"role": "assistant", "content": [block]}}


def image_block(data=PNG, media_type="image/png"):
    encoded = base64.b64encode(data).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": encoded}}


@pytest.fixture
def account(layout):
    return layout.account_dir("work")


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "code" / "shop"
    folder.mkdir(parents=True)
    return folder


@pytest.fixture
def transcript(account):
    folder = account / "projects" / "-code-shop"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{SESSION}.jsonl"


def write_transcript(path, entries):
    path.write_text("".join(line(entry) for entry in entries), encoding="utf-8")


def by_origin(listing):
    result = {}
    for item in listing["items"]:
        result.setdefault(item["origin"], []).append(item)
    return result


def test_kind_and_mime_follow_the_extension():
    assert kind_of("a.PNG") == "image"
    assert kind_of("a.pdf") == "pdf"
    assert kind_of("a.md") == "text"
    assert kind_of("a.zip") == "other"
    assert mime_of("a.svg") == "image/svg+xml"
    assert mime_of("a.bin") == "application/octet-stream"


def test_shared_files_come_from_uploads_and_paste_cache(layout, account):
    (account / "uploads" / SESSION).mkdir(parents=True)
    (account / "uploads" / SESSION / "abc-image.png").write_bytes(PNG)
    (account / "paste-cache").mkdir()
    (account / "paste-cache" / "0123.txt").write_text("pasted text", encoding="utf-8")
    listing = MediaIndex(layout).listing()
    shared = {item["name"]: item for item in by_origin(listing)["shared"]}
    assert shared["abc-image.png"]["kind"] == "image"
    assert shared["abc-image.png"]["session"] == SESSION
    assert shared["abc-image.png"]["size"] == len(PNG)
    assert shared["abc-image.png"]["account"] == "work"
    assert shared["0123.txt"]["kind"] == "text"
    assert listing["accounts"] == ["personal", "work"]
    assert listing["omitted"] == 0


def test_pasted_images_are_decoded_on_demand(layout, transcript, project):
    write_transcript(transcript, [user_entry([{"type": "text", "text": "look"}, image_block()], str(project))])
    index = MediaIndex(layout)
    item = by_origin(index.listing())["pasted"][0]
    assert item["path"] == ""
    assert item["project"] == "shop"
    assert item["session"] == SESSION
    assert item["mime"] == "image/png"
    assert item["at"] > 0
    found, source, _ = index.find(item["id"])
    assert read_pasted(source) == PNG


def tool_use_entry(tool_id, name, arguments, cwd):
    block = {"type": "tool_use", "id": tool_id, "name": name, "input": arguments}
    return {"type": "assistant", "cwd": cwd, "timestamp": "2026-12-01T10:00:30.000Z", "message": {"content": [block]}}


def test_images_returned_by_a_screenshot_tool_are_screenshots(layout, transcript, project):
    result = {"type": "tool_result", "tool_use_id": "t1", "content": [image_block()]}
    tool = tool_use_entry("t1", "mcp__x__browser_take_screenshot", {}, str(project))
    entries = [tool, user_entry([result], str(project))]
    write_transcript(transcript, entries)
    index = MediaIndex(layout)
    item = by_origin(index.listing())["screenshot"][0]
    assert read_pasted(index.find(item["id"])[1]) == PNG


def test_images_returned_by_other_tools_are_not_screenshots(layout, transcript, project):
    result = {"type": "tool_result", "tool_use_id": "t2", "content": [image_block()]}
    tool = tool_use_entry("t2", "Read", {"file_path": "/x/photo.png"}, str(project))
    entries = [tool, user_entry([result], str(project))]
    write_transcript(transcript, entries)
    assert MediaIndex(layout).listing()["items"] == []


def test_pasted_image_with_a_bad_type_or_bad_data_is_skipped(layout, transcript, project):
    broken = {"type": "image", "source": {"type": "base64", "media_type": "image/svg+xml", "data": "AAAA"}}
    write_transcript(transcript, [user_entry([broken], str(project))])
    assert MediaIndex(layout).listing()["items"] == []


def test_read_pasted_rejects_garbage_data(layout, transcript, project):
    write_transcript(transcript, [user_entry([image_block(b"x")], str(project))])
    index = MediaIndex(layout)
    item = index.listing()["items"][0]
    source = dict(index.find(item["id"])[1])
    broken = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "!!!"}}
    transcript.write_text(line(user_entry([broken], "/")))
    with pytest.raises(MediaError):
        read_pasted(source)


def test_screenshots_are_found_in_tool_calls_and_playwright_folders(layout, transcript, project):
    shot = project / ".playwright-mcp" / "page.png"
    shot.parent.mkdir()
    shot.write_bytes(PNG)
    named = project / "Screenshot 2026.png"
    named.write_bytes(PNG)
    unreferenced = project / ".playwright-mcp" / "other.png"
    unreferenced.write_bytes(PNG)
    entries = [
        tool_entry("mcp__playwright__browser_take_screenshot", {"filename": "page.png"}, str(project)),
        tool_entry("Write", {"file_path": str(named), "content": "x"}, str(project)),
    ]
    write_transcript(transcript, entries)
    shots = {item["name"] for item in by_origin(MediaIndex(layout).listing())["screenshot"]}
    assert shots == {"page.png", "Screenshot 2026.png", "other.png"}


def test_playwright_path_in_a_tool_result_is_found(layout, transcript, project):
    shot = project / ".playwright-mcp" / "later.png"
    shot.parent.mkdir()
    shot.write_bytes(PNG)
    text = {"type": "tool_result", "content": [{"type": "text", "text": "Saved to .playwright-mcp/later.png"}]}
    write_transcript(transcript, [user_entry([text], str(project))])
    assert [item["name"] for item in by_origin(MediaIndex(layout).listing())["screenshot"]] == ["later.png"]


def test_created_files_need_to_exist_and_have_a_media_type(layout, transcript, project):
    report = project / "report.md"
    report.write_text("# Report", encoding="utf-8")
    code = project / "app.py"
    code.write_text("print(1)", encoding="utf-8")
    entries = [
        tool_entry("Write", {"file_path": str(report), "content": "x"}, str(project)),
        tool_entry("Write", {"file_path": str(code), "content": "x"}, str(project)),
        tool_entry("Write", {"file_path": str(project / "gone.pdf"), "content": "x"}, str(project)),
        tool_entry("Write", {"file_path": "report.md", "content": "x"}, str(project)),
    ]
    write_transcript(transcript, entries)
    created = by_origin(MediaIndex(layout).listing())["created"]
    assert [(item["name"], item["kind"], item["project"]) for item in created] == [("report.md", "text", "shop")]


def test_downloads_are_resolved_against_the_session_folder(layout, transcript, project):
    (project / "tool.tgz").write_bytes(b"data")
    command = "curl -sSL -o tool.tgz https://example.com/tool.tgz && curl -o missing.bin https://example.com/m"
    write_transcript(transcript, [tool_entry("Bash", {"command": command}, str(project))])
    downloaded = by_origin(MediaIndex(layout).listing())["downloaded"]
    assert [(item["name"], item["kind"]) for item in downloaded] == [("tool.tgz", "other")]


def test_secret_files_are_never_listed_or_served(layout, transcript, project):
    secret = project / ".env"
    secret.write_text("KEY=1", encoding="utf-8")
    key = project / "deploy.pem"
    key.write_text("x", encoding="utf-8")
    ssh = project / ".ssh"
    ssh.mkdir()
    (ssh / "notes.txt").write_text("x", encoding="utf-8")
    entries = [
        tool_entry(
            "Bash", {"command": f"curl -o {secret} https://x.test/a; curl -o {key} https://x.test/b"}, str(project)
        ),
        tool_entry("Bash", {"command": f"curl -o {ssh}/notes.txt https://x.test/c"}, str(project)),
        tool_entry("Write", {"file_path": str(project / "password-token.txt"), "content": "x"}, str(project)),
    ]
    (project / "password-token.txt").write_text("x", encoding="utf-8")
    write_transcript(transcript, entries)
    assert MediaIndex(layout).listing()["items"] == []


def test_a_symlink_is_not_listed(layout, transcript, project, tmp_path):
    target = tmp_path / "outside.png"
    target.write_bytes(PNG)
    link = project / "link.png"
    link.symlink_to(target)
    (project / "ok.png").write_bytes(PNG)
    command = f"curl -o {link} https://x.test/a; curl -o {project}/ok.png https://x.test/b"
    entries = [tool_entry("Bash", {"command": command}, str(project))]
    write_transcript(transcript, entries)
    names = [item["name"] for item in MediaIndex(layout).listing()["items"]]
    assert names == ["ok.png"]


def test_a_shared_symlink_that_leaves_the_account_is_not_listed(layout, account, tmp_path):
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG)
    (account / "uploads" / SESSION).mkdir(parents=True)
    (account / "uploads" / SESSION / "link.png").symlink_to(outside)
    assert MediaIndex(layout).listing()["items"] == []


def test_unknown_and_forged_ids_are_not_found(layout, account, tmp_path):
    (account / "uploads" / SESSION).mkdir(parents=True)
    (account / "uploads" / SESSION / "a.png").write_bytes(PNG)
    index = MediaIndex(layout)
    index.listing()
    for forged in ("nope", "../../etc/passwd", "/etc/passwd", str(account / "uploads" / SESSION / "a.png"), ""):
        assert index.find(forged) is None


def test_serving_checks_the_file_again(layout, account):
    folder = account / "uploads" / SESSION
    folder.mkdir(parents=True)
    path = folder / "a.png"
    path.write_bytes(PNG)
    index = MediaIndex(layout)
    item = index.listing()["items"][0]
    found, source, directory = index.find(item["id"])
    assert file_path_for(found, source, directory) == path
    path.unlink()
    path.symlink_to(layout.account_dir("personal"))
    with pytest.raises(MediaError):
        file_path_for(found, source, directory)


def test_the_listing_is_newest_first(layout, account):
    folder = account / "uploads" / SESSION
    folder.mkdir(parents=True)
    for number in range(3):
        path = folder / f"{number}.png"
        path.write_bytes(PNG)
        os.utime(path, (1_700_000_000 + number * 100, 1_700_000_000 + number * 100))
    listing = MediaIndex(layout).listing()
    assert [item["name"] for item in listing["items"]] == ["2.png", "1.png", "0.png"]
    assert listing["items"][0]["at"] == 1_700_000_200_000


def test_account_filter(layout, account):
    (account / "paste-cache").mkdir()
    (account / "paste-cache" / "a.txt").write_text("a", encoding="utf-8")
    other = layout.account_dir("personal") / "paste-cache"
    other.mkdir()
    (other / "b.txt").write_text("b", encoding="utf-8")
    index = MediaIndex(layout)
    assert [item["name"] for item in index.listing("work")["items"]] == ["a.txt"]
    assert len(index.listing()["items"]) == 2
    assert len(index.listing("nobody")["items"]) == 2


def test_a_poll_only_reads_the_new_lines_of_a_grown_transcript(layout, transcript, project):
    write_transcript(transcript, [user_entry([image_block()], str(project))])
    index = MediaIndex(layout)
    assert len(index.listing()["items"]) == 1
    state = index.caches["work"][transcript]
    first_offset = state["offset"]
    with transcript.open("a", encoding="utf-8") as handle:
        handle.write(line(user_entry([image_block(b"two")], str(project), "2026-12-01T11:00:00.000Z")))
    assert len(index.listing()["items"]) == 2
    assert index.caches["work"][transcript] is state
    assert state["offset"] > first_offset


def test_an_unchanged_transcript_is_not_read_again(layout, transcript, project):
    write_transcript(transcript, [user_entry([image_block()], str(project))])
    index = MediaIndex(layout)
    index.listing()
    state = index.caches["work"][transcript]
    index.listing()
    index.listing()
    assert len(state["records"]) == 1


def test_a_half_written_last_line_waits(layout, transcript, project):
    text = line(user_entry([image_block()], str(project)))
    transcript.write_text(text + text[:30], encoding="utf-8")
    index = MediaIndex(layout)
    assert len(index.listing()["items"]) == 1
    assert index.caches["work"][transcript]["offset"] == len(text.encode())


def test_a_shrunk_transcript_is_read_from_the_start(layout, transcript, project):
    entries = [user_entry([image_block()], str(project)), user_entry([image_block(b"2")], str(project))]
    write_transcript(transcript, entries)
    index = MediaIndex(layout)
    assert len(index.listing()["items"]) == 2
    write_transcript(transcript, [user_entry([image_block()], str(project))])
    assert len(index.listing()["items"]) == 1


def test_a_removed_transcript_is_forgotten(layout, transcript, project):
    write_transcript(transcript, [user_entry([image_block()], str(project))])
    index = MediaIndex(layout)
    index.listing()
    transcript.unlink()
    assert index.listing()["items"] == []
    assert index.caches["work"] == {}


def test_headers_sandbox_text_and_svg_and_mark_downloads():
    text = {"kind": "text", "mime": "text/markdown", "name": "a b.md"}
    image = {"kind": "image", "mime": "image/png", "name": "a.png"}
    svg = {"kind": "image", "mime": "image/svg+xml", "name": "a.svg"}
    page = {"kind": "text", "mime": "text/html", "name": "a.html"}
    assert "Content-Security-Policy" in response_headers(text)
    assert "Content-Security-Policy" in response_headers(svg)
    assert "Content-Security-Policy" in response_headers(page)
    plain = response_headers(image)
    assert plain["Content-Security-Policy"] == "frame-ancestors 'self'"
    assert plain["X-Content-Type-Options"] == "nosniff"
    assert plain["Cache-Control"] == "private, max-age=60"
    assert response_headers(text, download=True)["Content-Disposition"] == "attachment; filename*=UTF-8''a%20b.md"


def test_secret_names_match_in_any_case_and_with_a_leading_dot():
    names = [
        "/h/.claude/.credentials.json",
        "/h/.npmrc",
        "/h/.git-credentials",
        "/h/.pgpass",
        "/h/KEY.PEM",
        "/h/.ENV",
        "/h/.claude.json",
        "/h/.config/gh/hosts.yml",
        "/h/.kube/config",
        "/h/store.keystore",
    ]
    assert all(is_secret_path(name) for name in names)
    assert not is_secret_path("/h/work/photo.png")


def test_a_download_into_the_account_folder_is_not_listed(layout, transcript, project, account):
    (account / "settings.json").write_text("{}", encoding="utf-8")
    (account / "history.txt").write_text("x", encoding="utf-8")
    command = f"curl -o {account}/settings.json https://x.test/a; curl -o {account}/history.txt https://x.test/b"
    write_transcript(transcript, [tool_entry("Bash", {"command": command}, str(project))])
    assert MediaIndex(layout).listing()["items"] == []


def test_downloads_need_a_media_extension(layout, transcript, project):
    for name in ("run.sh", "x.AppImage", "a.desktop", "keep.png"):
        (project / name).write_bytes(PNG)
    names = ("run.sh", "x.AppImage", "a.desktop", "keep.png")
    command = "; ".join(f"curl -o {name} https://x.test/{name}" for name in names)
    write_transcript(transcript, [tool_entry("Bash", {"command": command}, str(project))])
    assert [item["name"] for item in MediaIndex(layout).listing()["items"]] == ["keep.png"]


def test_a_multi_line_download_command_is_found(layout, transcript, project):
    (project / "out").mkdir()
    (project / "out" / "a.png").write_bytes(PNG)
    command = "mkdir -p out\ncurl -sL https://x.test/a -o out/a.png"
    write_transcript(transcript, [tool_entry("Bash", {"command": command}, str(project))])
    assert [item["name"] for item in MediaIndex(layout).listing()["items"]] == ["a.png"]


def test_a_file_in_several_transcripts_keeps_the_newest_time_and_session(layout, account, project):
    shot = project / "report.pdf"
    shot.write_bytes(b"%PDF")
    folder = account / "projects" / "-code-shop"
    folder.mkdir(parents=True)
    old = tool_entry("Write", {"file_path": str(shot), "content": "x"}, str(project), "2026-06-01T10:00:00.000Z")
    new = tool_entry("Write", {"file_path": str(shot), "content": "x"}, str(project), "2026-12-01T10:00:00.000Z")
    write_transcript(folder / "aaaa-old.jsonl", [new])
    write_transcript(folder / "bbbb-new.jsonl", [old])
    item = MediaIndex(layout).listing()["items"][0]
    assert item["session"] == "aaaa-old"
    assert item["at"] > 1780000000000


def test_ids_with_a_wrong_shape_never_rebuild_the_index(layout, account):
    class Counting(MediaIndex):
        rebuilds = 0

        def refresh(self, names):
            self.rebuilds += 1
            super().refresh(names)

    index = Counting(layout)
    index.listing()
    before = index.rebuilds
    for forged in ("zzz", "../../x", "A" * 24, "", None):
        assert index.find(forged) is None
    assert index.rebuilds == before


def test_a_missing_id_rebuilds_the_index_at_most_once_in_a_while(layout, account):
    now = [100.0]

    class Counting(MediaIndex):
        rebuilds = 0

        def refresh(self, names):
            self.rebuilds += 1
            super().refresh(names)

    index = Counting(layout, clock=lambda: now[0])
    for _ in range(5):
        assert index.find("0" * 24) is None
    assert index.rebuilds == 1
    now[0] += 10
    assert index.find("0" * 24) is None
    assert index.rebuilds == 2


def test_a_line_over_the_limit_is_dropped_but_counted():
    handle = io.BytesIO(b"x" * 25 + b"\nshort\n")
    assert next_line(handle, 10) == (b"", 26, True)
    assert next_line(handle, 10) == (b"short\n", 6, True)
    assert next_line(handle, 10) == (b"", 0, False)
    assert next_line(io.BytesIO(b"x" * 25), 10) == (b"", 25, False)


def test_a_pasted_line_over_the_limit_is_refused():
    with pytest.raises(MediaError):
        whole_line(io.BytesIO(b"x" * 25 + b"\n"), 10)
    assert whole_line(io.BytesIO(b"abc\n"), 10) == "abc\n"


def test_only_viewable_files_are_opened_with_an_editor(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(PNG)
    script = tmp_path / "run.sh"
    script.write_text("x", encoding="utf-8")
    runnable = tmp_path / "b.png"
    runnable.write_bytes(PNG)
    runnable.chmod(0o755)
    assert safe_to_open({"kind": "image", "name": "a.png"}, image)
    assert not safe_to_open({"kind": "other", "name": "run.sh"}, script)
    assert not safe_to_open({"kind": "image", "name": "b.png"}, runnable)
    assert not safe_to_open({"kind": "text", "name": "page.html"}, image)

import json

import pytest

from hub_for_claude import remotes

NOW = 1_800_000_000


def write_login(layout, account, machine="local-machine", expires=NOW + 3600, scopes=("user:sessions:claude_code",)):
    directory = layout.account_dir(account)
    login = {
        "accessToken": "secret-token",
        "expiresAt": expires * 1000,
        "scopes": list(scopes),
        "organizationUuid": "org-1",
    }
    (directory / ".credentials.json").write_text(json.dumps({"claudeAiOauth": login}))
    (directory / ".claude.json").write_text(json.dumps({"remoteControlMachineId": machine}))


def session(identifier, machine, title="A session", **changes):
    document = {
        "id": f"cse_{identifier}",
        "title": title,
        "status": "active",
        "status_bucket": "working",
        "connection_status": "connected",
        "updated_at": "2026-12-21T10:00:00Z",
        "tags": [f"machine-id:{machine}", "remote-control-repl"],
        "external_metadata": {
            "context_usage": {"used_tokens": 10, "max_tokens": 100},
            "current_branches": {"a/b": "main"},
        },
    }
    document.update(changes)
    return document


class Service:
    """A stand-in for claude.ai: it answers every call with the pages it was given."""

    def __init__(self, pages, status=200):
        self.pages, self.status, self.calls = pages, status, []

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        index = len(self.calls) - 1
        page = self.pages[min(index, len(self.pages) - 1)]
        cursor = f"page{index + 1}" if index + 1 < len(self.pages) else None
        return self.status, json.dumps({"data": page, "next_cursor": cursor})


def make_board(layout, tmp_path, service):
    return remotes.RemoteBoard(layout, tmp_path / "remotes.json", service, lambda: NOW)


def test_the_login_comes_from_the_credentials_file(layout):
    write_login(layout, "personal")

    login = remotes.read_login(layout.account_dir("personal"), NOW)

    assert login == {"token": "secret-token", "organization": "org-1"}


def test_an_expired_login_says_how_to_renew_it(layout):
    write_login(layout, "personal", expires=NOW - 5)

    with pytest.raises(remotes.RemoteError, match="expired"):
        remotes.read_login(layout.account_dir("personal"), NOW)


def test_a_login_without_the_sessions_scope_is_refused(layout):
    write_login(layout, "personal", scopes=("user:profile",))

    with pytest.raises(remotes.RemoteError, match="cannot read Claude Code sessions"):
        remotes.read_login(layout.account_dir("personal"), NOW)


def test_an_account_without_credentials_is_refused(layout):
    with pytest.raises(remotes.RemoteError, match="not logged in"):
        remotes.read_login(layout.account_dir("personal"), NOW)


def test_the_request_carries_the_token_and_the_beta_header(layout):
    write_login(layout, "personal")
    service = Service([[]])

    remotes.fetch_sessions(remotes.read_login(layout.account_dir("personal"), NOW), service)

    url, headers = service.calls[0]
    assert url.startswith(remotes.SESSIONS_URL)
    assert headers["Authorization"] == "Bearer secret-token"
    assert headers["anthropic-beta"] == remotes.BETA_HEADER


def test_the_pages_are_followed_until_the_cursor_ends():
    service = Service([[session("1", "m")], [session("2", "m")]])

    found = remotes.fetch_sessions({"token": "t", "organization": ""}, service)

    assert [item["id"] for item in found] == ["cse_1", "cse_2"]
    assert "cursor=page1" in service.calls[1][0]


def test_a_refused_login_is_reported():
    with pytest.raises(remotes.RemoteError, match="refused the login"):
        remotes.fetch_sessions({"token": "t", "organization": ""}, Service([[]], status=401))


def test_an_unexpected_status_is_reported():
    with pytest.raises(remotes.RemoteError, match="status 500"):
        remotes.fetch_sessions({"token": "t", "organization": ""}, Service([[]], status=500))


def test_an_answer_in_the_wrong_shape_is_reported():
    with pytest.raises(remotes.RemoteError, match="does not understand"):
        remotes.fetch_sessions({"token": "t", "organization": ""}, lambda *_: (200, "[]"))


def test_the_machine_comes_from_the_tag():
    assert remotes.machine_id_of(session("1", "abc")) == "abc"
    assert remotes.machine_id_of({"tags": ["other"]}) == ""


def test_the_link_opens_the_session_on_claude_ai():
    assert remotes.link_of("cse_01Abc") == "https://claude.ai/code/session_01Abc"


def test_a_summary_holds_what_the_view_shows():
    summary = remotes.session_summary(session("1", "m", status_line="Waiting for you"), "personal")

    assert summary["title"] == "A session"
    assert summary["bucket"] == "working"
    assert summary["statusLine"] == "Waiting for you"
    assert summary["connected"] is True
    assert summary["branch"] == "main"
    assert (summary["contextUsed"], summary["contextMax"]) == (10, 100)
    assert summary["url"] == "https://claude.ai/code/session_1"


def test_a_summary_copes_with_missing_metadata():
    summary = remotes.session_summary({"id": "cse_9", "tags": []}, "work")

    assert summary["title"] == "cse_9"
    assert summary["branch"] == ""
    assert summary["contextMax"] == 0


def test_sessions_of_this_machine_and_archived_ones_are_left_out():
    by_account = {"personal": [session("1", "local"), session("2", "vm"), session("3", "vm", status="archived")]}

    groups = remotes.group_by_machine(by_account, {"local"})

    assert list(groups) == ["vm"]
    assert [item["id"] for item in groups["vm"]] == ["cse_2"]


def test_the_newest_session_of_a_machine_comes_first():
    older = session("1", "vm", updated_at="2026-12-20T10:00:00Z")
    newer = session("2", "vm", updated_at="2026-12-21T10:00:00Z")

    groups = remotes.group_by_machine({"personal": [older, newer]}, set())

    assert [item["id"] for item in groups["vm"]] == ["cse_2", "cse_1"]


def test_a_machine_nobody_named_is_listed_as_unknown(layout, tmp_path):
    write_login(layout, "personal")
    write_login(layout, "work", machine="work-machine")
    board = make_board(layout, tmp_path, Service([[session("1", "vm"), session("2", "local-machine")]]))

    listing = board.listing()

    assert [(item["machineId"], item["known"], item["label"]) for item in listing["machines"]] == [("vm", False, "")]


def test_a_saved_label_names_the_machine(layout, tmp_path):
    write_login(layout, "personal")
    board = make_board(layout, tmp_path, Service([[session("1", "vm")]]))
    board.save_remote("vm", "  Proxmox   VM ", True)

    machine = board.listing()["machines"][0]

    assert (machine["label"], machine["known"], machine["sessionCount"]) == ("Proxmox VM", True, 1)


def test_a_disabled_remote_keeps_its_count_but_hides_its_sessions(layout, tmp_path):
    write_login(layout, "personal")
    board = make_board(layout, tmp_path, Service([[session("1", "vm")]]))
    board.save_remote("vm", "Proxmox VM", False)

    machine = board.listing()["machines"][0]

    assert (machine["enabled"], machine["sessionCount"], machine["sessions"]) == (False, 1, [])


def test_a_saved_remote_without_sessions_stays_in_the_list(layout, tmp_path):
    write_login(layout, "personal")
    board = make_board(layout, tmp_path, Service([[]]))
    board.save_remote("vm", "Proxmox VM", True)

    machine = board.listing()["machines"][0]

    assert (machine["label"], machine["sessionCount"]) == ("Proxmox VM", 0)


def test_forgetting_a_remote_removes_the_label(layout, tmp_path):
    write_login(layout, "personal")
    board = make_board(layout, tmp_path, Service([[]]))
    board.save_remote("vm", "Proxmox VM", True)

    board.forget_remote("vm")

    assert board.listing()["machines"] == []


def test_a_failing_account_is_reported_and_the_others_still_load(layout, tmp_path):
    write_login(layout, "personal")
    write_login(layout, "work", expires=NOW - 1)
    board = make_board(layout, tmp_path, Service([[session("1", "vm")]]))

    listing = board.listing()

    assert [item["account"] for item in listing["errors"]] == ["work"]
    assert len(listing["machines"]) == 1


def test_the_answer_is_reused_for_a_short_time(layout, tmp_path):
    write_login(layout, "personal")
    service = Service([[]])
    board = make_board(layout, tmp_path, service)

    board.listing()
    board.listing()
    board.listing(refresh=True)

    assert len(service.calls) == 2


def test_the_token_never_reaches_the_listing(layout, tmp_path):
    write_login(layout, "personal")
    board = make_board(layout, tmp_path, Service([[session("1", "vm")]]))

    assert "secret-token" not in json.dumps(board.listing())


def test_an_account_without_a_claude_ai_login_is_skipped_without_an_error(layout, tmp_path):
    write_login(layout, "personal")
    board = make_board(layout, tmp_path, Service([[session("1", "vm")]]))
    (layout.account_dir("work") / ".credentials.json").unlink(missing_ok=True)

    listing = board.listing()

    assert listing["errors"] == []
    assert len(listing["machines"]) == 1


def test_a_session_that_two_accounts_both_return_is_listed_once():
    shared = session("1", "vm")

    groups = remotes.group_by_machine({"personal": [shared], "work": [shared]}, set())

    assert len(groups["vm"]) == 1


def test_a_turned_off_board_never_asks_claude_ai(layout, tmp_path):
    write_login(layout, "personal")
    service = Service([[session("1", "vm")]])
    board = remotes.RemoteBoard(layout, tmp_path / "remotes.json", service, lambda: NOW, enabled=False)

    assert board.listing() == {"machines": [], "errors": []}
    assert service.calls == []

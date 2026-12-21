import json
import os
import subprocess

import pytest

from hub_for_claude import remotes, ssh_remotes
from hub_for_claude.remotes_test import NOW

ALIVE = 1
DEAD = 0


def write_config(layout, content):
    layout.config_directory.mkdir(parents=True, exist_ok=True)
    text = content if isinstance(content, str) else json.dumps(content)
    (layout.config_directory / ssh_remotes.CONFIG_FILE).write_text(text)


def record(pid, alive=ALIVE, directory="/home/me/.claude", screen="-", **changes):
    document = {
        "sessionId": f"id-{pid}",
        "cwd": "/srv/app",
        "name": "Fix it",
        "status": "busy",
        "updatedAt": 1_800_000_000_000,
    }
    document.update(changes)
    return f"{ssh_remotes.MARKER} {alive} {pid} {screen} {directory}\n{json.dumps(document)}\n"


class FakeSsh:
    """A stand-in for the ssh command: it answers each call with the output and exit code it was given."""

    def __init__(self, output="", code=0, error=""):
        self.answer, self.calls = (code, output, error), []

    def __call__(self, command, script, timeout):
        self.calls.append((command, script, timeout))
        return self.answer


def entry(**changes):
    found, problem = ssh_remotes.parse_entry({"host": "vm.lan", **changes}, 1)
    assert not problem
    return found


def test_no_config_file_means_no_remotes(layout):
    assert ssh_remotes.load_entries(layout.config_directory) == ([], [])


def test_an_entry_gets_defaults(layout):
    write_config(layout, [{"host": "me@vm.lan"}])

    entries, problems = ssh_remotes.load_entries(layout.config_directory)

    assert problems == []
    assert entries == [
        {"name": "me@vm.lan", "host": "me@vm.lan", "directories": ["~/.claude"], "options": [], "enabled": True}
    ]


def test_an_entry_can_set_name_directories_options_and_enabled(layout):
    write_config(
        layout,
        [
            {
                "name": "Proxmox VM",
                "host": "vm",
                "directories": ["~/.claude-work"],
                "options": ["-p", "2222"],
                "enabled": False,
            }
        ],
    )

    entries, _ = ssh_remotes.load_entries(layout.config_directory)

    assert entries[0] == {
        "name": "Proxmox VM",
        "host": "vm",
        "directories": ["~/.claude-work"],
        "options": ["-p", "2222"],
        "enabled": False,
    }


@pytest.mark.parametrize(
    "item",
    [
        {},
        {"host": "-oProxyCommand=x"},
        {"host": "a b"},
        {"host": "vm", "directories": []},
        {"host": "vm", "options": "-v"},
        "vm",
    ],
)
def test_an_unusable_entry_is_reported_and_skipped(layout, item):
    write_config(layout, [item, {"host": "good"}])

    entries, problems = ssh_remotes.load_entries(layout.config_directory)

    assert [found["host"] for found in entries] == ["good"]
    assert len(problems) == 1 and "entry 1" in problems[0]


def test_a_name_that_is_used_twice_is_reported(layout):
    write_config(layout, [{"host": "a", "name": "VM"}, {"host": "b", "name": "VM"}])

    entries, problems = ssh_remotes.load_entries(layout.config_directory)

    assert len(entries) == 1 and "used twice" in problems[0]


@pytest.mark.parametrize("content", ["not json", '{"host": "vm"}'])
def test_a_broken_config_file_is_reported(layout, content):
    write_config(layout, content)

    entries, problems = ssh_remotes.load_entries(layout.config_directory)

    assert entries == [] and len(problems) == 1


def test_the_command_never_asks_for_a_password_and_ends_the_options_before_the_host():
    command = ssh_remotes.ssh_command(entry(options=["-p", "2222"], directories=["~/.claude", "/data/my dir"]))

    assert command[:5] == ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={ssh_remotes.CONNECT_SECONDS}"]
    assert command.index("-p") < command.index("--") < command.index("vm.lan")
    assert command[-3:] == ["--", "'~/.claude'", "'/data/my dir'"]


def test_a_live_session_is_listed_with_its_status():
    output = record(11, status="busy", bridgeSessionId="session_01Abc") + record(12, status="idle", name="")

    sessions = ssh_remotes.sessions_of(output)

    assert {item["id"]: item["bucket"] for item in sessions} == {"id-11": "working", "id-12": "completed"}
    first = next(item for item in sessions if item["id"] == "id-11")
    assert first["title"] == "Fix it"
    assert first["url"] == "https://claude.ai/code/session_01Abc"
    assert first["statusLine"] == "/srv/app"
    assert first["updatedAt"].startswith("2027-")
    assert next(item for item in sessions if item["id"] == "id-12")["title"] == "app"
    assert next(item for item in sessions if item["id"] == "id-12")["url"] == ""


def test_a_dead_process_and_a_broken_file_are_left_out():
    output = record(1, alive=DEAD) + f"{ssh_remotes.MARKER} 1 2 - /d\n{{broken\n" + record(3)

    assert [item["id"] for item in ssh_remotes.sessions_of(output)] == ["id-3"]


def test_a_remote_gives_a_machine_with_its_sessions():
    machines, errors = ssh_remotes.fetch_all([entry(name="VM")], FakeSsh(record(7)))

    assert errors == []
    assert machines[0]["machineId"] == "ssh:VM" and machines[0]["kind"] == "ssh"
    assert machines[0]["host"] == "vm.lan" and machines[0]["sessionCount"] == 1


def test_a_failed_ssh_call_gives_an_error_with_the_first_line_of_the_message():
    run = FakeSsh(code=255, error="\nssh: connect to host vm.lan port 22: Connection refused\nmore\n")

    machines, errors = ssh_remotes.fetch_all([entry()], run)

    assert machines[0]["sessions"] == []
    assert errors == [
        {"account": "ssh", "message": "vm.lan (vm.lan): ssh: connect to host vm.lan port 22: Connection refused"}
    ]


def test_a_missing_ssh_command_is_reported():
    def run(*_):
        raise ssh_remotes.SshError("the ssh command is not installed on this computer")

    _, errors = ssh_remotes.fetch_all([entry()], run)

    assert "not installed" in errors[0]["message"]


def test_a_disabled_remote_is_not_contacted():
    run = FakeSsh(record(1))

    machines, errors = ssh_remotes.fetch_all([entry(enabled=False)], run)

    assert run.calls == [] and errors == []
    assert machines[0]["enabled"] is False and machines[0]["sessions"] == []


def test_the_board_lists_ssh_remotes_before_the_claude_ai_machines(layout, tmp_path):
    write_config(layout, [{"name": "VM", "host": "vm.lan"}, {"host": "-bad"}])
    run = FakeSsh(record(5))
    board = remotes.RemoteBoard(
        layout, tmp_path / "remotes.json", lambda *_: (200, '{"data": []}'), lambda: NOW, ssh_run=run
    )

    listing = board.listing()

    assert [machine["machineId"] for machine in listing["machines"]] == ["ssh:VM"]
    assert listing["errors"][0]["account"] == "config"


def test_the_remote_script_runs_on_a_real_shell(tmp_path):
    home = tmp_path / "home"
    sessions = home / ".claude" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / f"{os.getpid()}.json").write_text('{"sessionId": "alive"}')
    (sessions / "99999999.json").write_text('{"sessionId": "dead"}')
    (sessions / "notes.json").write_text("{}")

    done = subprocess.run(
        ["sh", "-s", "--", "~/.claude"],
        input=ssh_remotes.REMOTE_SCRIPT,
        capture_output=True,
        text=True,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
    )

    ids = [item["id"] for item in ssh_remotes.sessions_of(done.stdout)]
    assert done.returncode == 0
    assert ids == ["alive"]


def test_a_session_in_a_screen_session_names_it():
    sessions = ssh_remotes.sessions_of(record(1, screen="claude") + record(2))

    assert {item["id"]: item["screen"] for item in sessions} == {"id-1": "claude", "id-2": ""}


def test_a_screen_name_with_odd_characters_is_ignored():
    assert ssh_remotes.sessions_of(record(1, screen="a;rm"))[0]["screen"] == ""


def test_the_terminal_command_attaches_to_the_screen_without_taking_it_from_another_terminal():
    command = ssh_remotes.attach_command(entry(options=["-p", "2222"]), "claude")

    assert command == ["ssh", "-t", "-p", "2222", "--", "vm.lan", "screen", "-U", "-x", "claude"]


def test_a_bad_screen_name_gives_no_terminal_command():
    with pytest.raises(ssh_remotes.SshError):
        ssh_remotes.attach_command(entry(), "a b")


def test_a_prompt_is_sent_on_one_line_through_the_input_of_ssh():
    run = FakeSsh()

    sent = ssh_remotes.send_prompt(entry(), "claude", 'first line\n  second "line"', run)

    command, script, _ = run.calls[0]
    assert sent is True
    assert script == 'first line second "line"'
    assert "BatchMode=yes" in command and command.index("--") < command.index("vm.lan")
    assert command[-1] == "claude"


def test_an_empty_prompt_or_a_bad_screen_name_is_not_sent():
    run = FakeSsh()

    assert ssh_remotes.send_prompt(entry(), "claude", "  \n ", run) is False
    assert ssh_remotes.send_prompt(entry(), "a;b", "hello", run) is False
    assert run.calls == []


def test_a_failed_send_is_reported():
    assert ssh_remotes.send_prompt(entry(), "claude", "hi", FakeSsh(code=1)) is False


def test_the_board_finds_the_target_of_a_listed_session(layout, tmp_path):
    write_config(layout, [{"name": "VM", "host": "vm.lan"}])
    run = FakeSsh(record(5, screen="claude") + record(6))
    board = remotes.RemoteBoard(
        layout, tmp_path / "remotes.json", lambda *_: (200, '{"data": []}'), lambda: NOW, ssh_run=run
    )

    found = board.ssh_target("ssh:VM", "id-5")

    assert found[0]["host"] == "vm.lan" and found[1] == "claude"
    assert board.ssh_target("ssh:VM", "id-6") is None
    assert board.ssh_target("ssh:Other", "id-5") is None
    assert board.ssh_target("ssh:VM", "unknown") is None

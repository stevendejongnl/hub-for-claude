"""Remote machines: Claude Code sessions on other computers that have Remote Control on.

Claude Code has no command that lists them, so this asks the same claude.ai endpoint that its own session
list uses. The endpoint is not documented and can change. The login token is read from the credentials file
of the account for each request. It is never stored, logged or sent anywhere else."""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from hub_for_claude import ssh_remotes

SESSIONS_URL = "https://api.anthropic.com/v1/code/sessions"
BETA_HEADER = "ccr-byoc-2025-07-29"
SESSION_LINK = "https://claude.ai/code/session_"
PAGE_SIZE = 50
PAGE_LIMIT = 3
TIMEOUT_SECONDS = 15
CACHE_SECONDS = 20
LABEL_LIMIT = 60
MACHINE_TAG = "machine-id:"


class RemoteError(Exception):
    pass


class NotLoggedIn(RemoteError):
    """The account has no claude.ai login, for example when it uses an API key. That is not a problem to show."""


def read_json_file(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_remotes(path):
    loaded = read_json_file(path)
    if not isinstance(loaded, list):
        return []
    return [item for item in loaded if isinstance(item, dict) and item.get("machineId")]


def save_remotes(path, remotes):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = target.with_suffix(".writing")
    scratch.write_text(json.dumps(remotes, indent=2), encoding="utf-8")
    os.replace(scratch, target)


def local_machine_id(account_directory):
    document = read_json_file(Path(account_directory) / ".claude.json")
    value = document.get("remoteControlMachineId") if isinstance(document, dict) else None
    return value if isinstance(value, str) else ""


def read_login(account_directory, now):
    document = read_json_file(Path(account_directory) / ".credentials.json")
    login = document.get("claudeAiOauth") if isinstance(document, dict) else None
    if not isinstance(login, dict) or not login.get("accessToken"):
        raise NotLoggedIn("this account is not logged in to claude.ai")
    if "user:sessions:claude_code" not in (login.get("scopes") or []):
        raise RemoteError("this login cannot read Claude Code sessions: log in again with claude.ai")
    if login.get("expiresAt", 0) / 1000 < now:
        raise RemoteError("the login has expired: start Claude Code once on this machine to renew it")
    return {"token": login["accessToken"], "organization": login.get("organizationUuid", "")}


def http_get(url, headers):
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as problem:
        return problem.code, ""
    except (urllib.error.URLError, OSError) as problem:
        raise RemoteError(f"claude.ai did not answer: {problem}") from problem


def request_headers(login):
    headers = {
        "Authorization": f"Bearer {login['token']}",
        "anthropic-beta": BETA_HEADER,
        "anthropic-version": "2023-06-01",
        "User-Agent": "hub-for-claude",
    }
    if login["organization"]:
        headers["x-organization-uuid"] = login["organization"]
    return headers


def page_url(cursor):
    query = {"limit": PAGE_SIZE}
    if cursor:
        query["cursor"] = cursor
    return f"{SESSIONS_URL}?{urllib.parse.urlencode(query)}"


def fetch_page(login, cursor, get):
    status, text = get(page_url(cursor), request_headers(login))
    if status in (401, 403):
        raise RemoteError("claude.ai refused the login: start Claude Code once on this machine to renew it")
    if status != 200:
        raise RemoteError(f"claude.ai answered with status {status}")
    try:
        document = json.loads(text)
    except ValueError as problem:
        raise RemoteError("claude.ai sent an answer this view does not understand") from problem
    items = document.get("data") if isinstance(document, dict) else None
    if not isinstance(items, list):
        raise RemoteError("claude.ai sent an answer this view does not understand")
    return items, document.get("next_cursor")


def fetch_sessions(login, get=http_get):
    sessions, cursor = [], None
    for _ in range(PAGE_LIMIT):
        items, cursor = fetch_page(login, cursor, get)
        sessions.extend(item for item in items if isinstance(item, dict))
        if not cursor:
            break
    return sessions


def machine_id_of(session):
    for tag in session.get("tags") or []:
        if isinstance(tag, str) and tag.startswith(MACHINE_TAG):
            return tag[len(MACHINE_TAG) :]
    return ""


def link_of(identifier):
    return SESSION_LINK + identifier.split("_", 1)[-1]


def first_branch(metadata):
    branches = metadata.get("current_branches")
    if not isinstance(branches, dict) or not branches:
        return ""
    return str(next(iter(branches.values())))


def number_of(value):
    return value if isinstance(value, (int, float)) else 0


def dict_of(value):
    return value if isinstance(value, dict) else {}


def session_summary(session, account):
    metadata = dict_of(session.get("external_metadata"))
    usage = dict_of(metadata.get("context_usage"))
    identifier = str(session.get("id", ""))
    return {
        "id": identifier,
        "account": account,
        "title": session.get("title") or identifier,
        "bucket": session.get("status_bucket") or "",
        "statusLine": session.get("status_line") or "",
        "connected": session.get("connection_status") == "connected",
        "branch": first_branch(metadata),
        "contextUsed": number_of(usage.get("used_tokens")),
        "contextMax": number_of(usage.get("max_tokens")),
        "updatedAt": session.get("updated_at") or "",
        "url": link_of(identifier),
    }


def is_listed(session):
    return session.get("status") != "archived" and bool(machine_id_of(session))


def group_by_machine(sessions_by_account, local_ids):
    groups, seen = {}, set()
    for account, sessions in sessions_by_account.items():
        for session in filter(is_listed, sessions):
            machine = machine_id_of(session)
            if machine not in local_ids and session.get("id") not in seen:
                seen.add(session.get("id"))
                groups.setdefault(machine, []).append(session_summary(session, account))
    for summaries in groups.values():
        summaries.sort(key=lambda item: item["updatedAt"], reverse=True)
    return groups


def machine_entry(machine, saved, summaries):
    enabled = saved.get("enabled", True)
    return {
        "machineId": machine,
        "label": saved.get("label", ""),
        "known": bool(saved),
        "enabled": enabled,
        "sessionCount": len(summaries),
        "sessions": summaries if enabled else [],
    }


def build_listing(remotes, groups, errors):
    saved = {item["machineId"]: item for item in remotes}
    machines = [machine_entry(machine, saved.get(machine, {}), groups.get(machine, [])) for machine in saved]
    machines += [machine_entry(machine, {}, groups[machine]) for machine in groups if machine not in saved]
    return {"machines": machines, "errors": errors}


def screen_of_session(machines, machine_id, session_id):
    sessions = [
        session for machine in machines if machine["machineId"] == machine_id for session in machine["sessions"]
    ]
    return next((item["screen"] for item in sessions if item["id"] == session_id and item.get("screen")), "")


def clean_label(value):
    return " ".join(str(value).split())[:LABEL_LIMIT]


class RemoteBoard:
    """The saved remotes and a short-lived copy of what claude.ai answered."""

    def __init__(self, layout, state_path, get=http_get, clock=time.time, enabled=True, ssh_run=ssh_remotes.run_ssh):
        self.layout, self.state_path, self.get, self.clock = layout, Path(state_path), get, clock
        self.ssh_run = ssh_run
        self.enabled = enabled
        self.cached = None

    def local_ids(self):
        ids = (local_machine_id(self.layout.account_dir(account)) for account in self.layout.account_names())
        return {identifier for identifier in ids if identifier}

    def account_sessions(self, account, errors):
        try:
            login = read_login(self.layout.account_dir(account), self.clock())
            return fetch_sessions(login, self.get)
        except NotLoggedIn:
            return []
        except RemoteError as problem:
            errors.append({"account": account, "message": str(problem)})
            return []

    def fetch_all(self):
        errors = []
        by_account = {account: self.account_sessions(account, errors) for account in self.layout.account_names()}
        entries, problems = ssh_remotes.load_entries(self.layout.config_directory)
        machines, ssh_errors = ssh_remotes.fetch_all(entries, self.ssh_run)
        errors += [{"account": "config", "message": problem} for problem in problems] + ssh_errors
        return by_account, errors, machines

    def fetched(self, refresh):
        now = self.clock()
        if refresh or self.cached is None or now - self.cached[0] > CACHE_SECONDS:
            self.cached = (now, *self.fetch_all())
        return self.cached[1:]

    def listing(self, refresh=False):
        if not self.enabled:
            return {"machines": [], "errors": []}
        by_account, errors, ssh_machines = self.fetched(refresh)
        groups = group_by_machine(by_account, self.local_ids())
        listing = build_listing(load_remotes(self.state_path), groups, errors)
        return {**listing, "machines": ssh_machines + listing["machines"]}

    def ssh_target(self, machine_id, session_id):
        """The config entry and the screen session of a session that the listing showed, or None."""
        entries, _ = ssh_remotes.load_entries(self.layout.config_directory)
        _, _, machines = self.fetched(False)
        entry = next((item for item in entries if ssh_remotes.MACHINE_PREFIX + item["name"] == machine_id), None)
        screen = screen_of_session(machines, machine_id, session_id)
        return (entry, screen) if entry and screen else None

    def save_remote(self, machine_id, label, enabled):
        remotes = [item for item in load_remotes(self.state_path) if item["machineId"] != machine_id]
        remotes.append({"machineId": machine_id, "label": clean_label(label), "enabled": bool(enabled)})
        save_remotes(self.state_path, remotes)

    def forget_remote(self, machine_id):
        remotes = [item for item in load_remotes(self.state_path) if item["machineId"] != machine_id]
        save_remotes(self.state_path, remotes)

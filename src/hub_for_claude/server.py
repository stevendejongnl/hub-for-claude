"""Local web server: JSON API plus the single page that browses the notes."""

import os
import sys
import threading
import time
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from hub_for_claude import (
    legacy,
    catalog,
    cleanup,
    external,
    files,
    health,
    inventory,
    projects,
    remotes,
    removal,
    revision,
    skills,
    ssh_remotes,
    sync,
    updates,
    usage,
)
from hub_for_claude import media
from hub_for_claude.workflows.activity import ActivityReader, transcript_path
from hub_for_claude.workflows.session_comments import add_comment, read_comments, update_comment
from hub_for_claude.workflows.session_changes import find_running_session, find_session_folder, read_changes
from hub_for_claude.workflows.session_terminal import run_command
from hub_for_claude.workflows.terminal_background import start_detached
from hub_for_claude.workflows.terminal_environment import read_environment
from hub_for_claude.workflows.terminals import build_backends, choose, describe, locate, session_command
from hub_for_claude.workflows.problems import Problems
from hub_for_claude.workflows.session_changes import repository_root, run_git
from hub_for_claude.workflows.sessions import process_is_alive, running_sessions
from hub_for_claude.workflows.task_board import TaskBoard
from hub_for_claude.workflows.snapshot import workflow_snapshot
from hub_for_claude.workflows.transcripts import TranscriptReader

STATIC_DIRECTORY = Path(__file__).parent / "static"
SCAN_SECONDS = 30
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# A page that was opened before the rename still sends the old value.
REQUIRED_HEADER = "x-requested-with"
HEADER_VALUES = (legacy.NAME, legacy.OLD_NAME)
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self' data:; frame-src 'self'; media-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    """Refuse other hosts (DNS rebinding) and writes that lack the custom header."""

    def __init__(self, app, allowed_hosts):
        super().__init__(app)
        self.allowed_hosts = allowed_hosts

    async def dispatch(self, request, call_next):
        request.app.state.last_request = time.monotonic()
        if request.headers.get("host", "") not in self.allowed_hosts:
            return PlainTextResponse("forbidden host", status_code=403)
        if request.method not in SAFE_METHODS and request.headers.get(REQUIRED_HEADER) not in HEADER_VALUES:
            return PlainTextResponse("missing request header", status_code=403)
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response


def reference_from(source):
    return source["account"], source["slug"], source["filename"]


def error_response(message, status_code):
    return JSONResponse({"error": message}, status_code=status_code)


def report_payload(report):
    return {"changes": report.changes, "warnings": report.warnings, "remote": report.remote}


async def index_page(request):
    return FileResponse(STATIC_DIRECTORY / "index.html")


def label_notes(notes, labels):
    for note in notes:
        label = labels.get(note["slug"], {"title": projects.slug_title(note["slug"]), "subtitle": note["slug"]})
        note["project_title"] = label["title"]
        note["project_subtitle"] = label["subtitle"]
    return notes


async def list_notes(request):
    labels = projects.slug_labels(current_scan(request.app)["scan"]["projects"])
    return JSONResponse(label_notes(catalog.list_notes(request.app.state.layout), labels))


async def get_note(request):
    account, slug, filename = reference_from(request.query_params)
    try:
        note = catalog.read_note(request.app.state.layout, account, slug, filename)
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 404)
    return JSONResponse(note)


async def put_note(request):
    body = await request.json()
    account, slug, filename = reference_from(body)
    try:
        modified_ns = catalog.write_note(
            request.app.state.layout, account, slug, filename, body["raw"], body["modified_ns"]
        )
    except catalog.StaleEdit as problem:
        return error_response(str(problem), 409)
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse({"modified_ns": modified_ns})


async def post_share(request):
    body = await request.json()
    account, slug, filename = reference_from(body)
    try:
        report = sync.share_note(request.app.state.layout, account, slug, filename)
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse(report_payload(report))


async def post_unshare(request):
    body = await request.json()
    try:
        report = sync.unshare_note(request.app.state.layout, body["slug"], body["filename"], body["keep_account"])
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse(report_payload(report))


async def post_delete(request):
    body = await request.json()
    if body.get("confirm") is not True:
        return error_response("confirmation required", 400)
    account, slug, filename = reference_from(body)
    try:
        destination = catalog.delete_note(
            request.app.state.layout, request.app.state.trash_root, account, slug, filename
        )
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse({"trash": str(destination)})


async def post_sync(request):
    report = await run_in_threadpool(sync.sync_everywhere, request.app.state.layout)
    return JSONResponse(report_payload(report))


async def post_fix_index(request):
    layout = request.app.state.layout
    removed = catalog.drop_dead_index_entries(layout, health.run_health_checks(layout))
    return JSONResponse({"removed": removed})


async def get_health(request):
    return JSONResponse(health.run_health_checks(request.app.state.layout))


async def get_cleanup(request):
    try:
        stale_days = int(request.query_params.get("stale_days", cleanup.DEFAULT_STALE_DAYS))
    except ValueError:
        return error_response("stale_days must be a number", 400)
    return JSONResponse(cleanup.find_candidates(request.app.state.layout, stale_days))


async def post_merge(request):
    body = await request.json()
    try:
        destination = cleanup.merge_notes(
            request.app.state.layout,
            request.app.state.trash_root,
            reference_from(body["keep"]),
            reference_from(body["fold"]),
        )
    except (ValueError, KeyError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse({"trash": str(destination)})


async def post_skill_preview(request):
    body = await request.json()
    try:
        references = [reference_from(note) for note in body["notes"]]
        preview = skills.preview_skill(
            request.app.state.layout, body["account"], body["name"], body.get("description", ""), references
        )
    except (ValueError, KeyError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse(preview)


async def post_skill(request):
    body = await request.json()
    try:
        path = skills.create_skill(request.app.state.layout, body["account"], body["name"], body["text"])
    except (ValueError, KeyError, OSError) as problem:
        return error_response(str(problem), 400)
    request.app.state.scan_cache = None
    return JSONResponse({"path": str(path)})


def current_scan(app, refresh=False):
    """Scanning every project folder takes a moment, so keep the result for a short while."""
    cache = app.state.scan_cache
    if refresh or cache is None or time.monotonic() - cache["at"] > SCAN_SECONDS:
        scan = projects.scan_projects(app.state.layout)
        tools = inventory.build_inventory(app.state.layout)
        known = projects.known_files(app.state.layout, scan, tools)
        cache = {"at": time.monotonic(), "scan": scan, "tools": tools, "known": known}
        app.state.scan_cache = cache
    return cache


async def get_revision(request):
    """The page asks this every few seconds. It also keeps the server alive while a window is open."""
    state = request.app.state
    current = await run_in_threadpool(revision.revision, state.layout)
    if state.revision not in (None, current):
        state.scan_cache = None
    state.revision = current
    return JSONResponse({"revision": current})


def project_summary(project):
    return {
        "slugs": project["slugs"],
        "name": project["name"],
        "subtitle": project["subtitle"],
        "path": project["path"],
        "exists": project["exists"],
        "accounts": project["accounts"],
        "note_count": project["note_count"],
        "file_count": len(project["files"]),
        "server_count": len(project["servers"]),
    }


async def list_projects(request):
    cache = current_scan(request.app, request.query_params.get("refresh") == "1")
    return JSONResponse([project_summary(project) for project in cache["scan"]["projects"]])


async def get_project(request):
    cache = current_scan(request.app)
    slug = request.query_params.get("slug", "")
    for project in cache["scan"]["projects"]:
        if slug in project["slugs"]:
            notes = [note for note in cache["scan"]["notes"] if note["slug"] in project["slugs"]]
            return JSONResponse({**project, "notes": notes})
    return error_response("unknown project", 404)


async def get_about(request):
    return JSONResponse(await run_in_threadpool(updates.about, request.app.state.updater))


async def post_update(request):
    try:
        version = await run_in_threadpool(updates.apply_update, request.app.state.updater)
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse({"installed": version})


async def post_restart(request):
    command = restart_command()
    if command is None:
        return error_response("could not work out how to restart: stop and start hub-for-claude yourself", 400)
    threading.Timer(0.5, os.execv, args=[command[0], command]).start()
    return JSONResponse({"restarting": True})


def restart_command():
    script = sys.argv[0]
    if os.path.isfile(script) and os.access(script, os.X_OK):
        return [script, *sys.argv[1:]]
    return None


async def get_usage(request):
    index = request.app.state.usage
    if not index.finished or request.query_params.get("refresh") == "1":
        index.start()
    return JSONResponse(index.snapshot())


async def get_inventory(request):
    return JSONResponse(current_scan(request.app, request.query_params.get("refresh") == "1")["tools"])


async def post_remove_tool(request):
    body = await request.json()
    if body.get("confirm") is not True:
        return error_response("confirmation required", 400)
    state = request.app.state
    try:
        destination = await run_in_threadpool(
            removal.remove, state.layout, state.trash_root, body["category"], body["id"]
        )
    except (ValueError, KeyError, OSError) as problem:
        return error_response(str(problem), 400)
    finally:
        state.scan_cache = None
    return JSONResponse({"trash": str(destination) if destination else ""})


def known_file(request, path):
    kind = current_scan(request.app)["known"].get(path)
    if kind is None:
        raise ValueError("not a file that Hub for Claude lists")
    return Path(path), kind


async def get_file(request):
    try:
        path, kind = known_file(request, request.query_params.get("path", ""))
        return JSONResponse(files.read_file(path, kind))
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 404)


async def put_file(request):
    body = await request.json()
    try:
        path, kind = known_file(request, body["path"])
        modified_ns = files.write_file(path, kind, body["raw"], body["modified_ns"])
    except catalog.StaleEdit as problem:
        return error_response(str(problem), 409)
    except (ValueError, KeyError, OSError) as problem:
        return error_response(str(problem), 400)
    current_scan(request.app, refresh=True)
    return JSONResponse({"modified_ns": modified_ns})


async def get_editors(request):
    state = request.app.state
    return JSONResponse(external.list_editors(state.layout.config_directory, state.desktop))


async def post_open_external(request):
    body = await request.json()
    try:
        if body.get("kind") == "file":
            path, kind = known_file(request, body["path"])
            if kind not in files.EDITABLE_KINDS:
                raise ValueError("this file is shown read-only")
        else:
            path = catalog.resolve_path(request.app.state.layout, body["account"], body["slug"], body["filename"])
        state = request.app.state
        label = external.open_in_editor(body["editor"], path, state.layout.config_directory, state.desktop)
    except (ValueError, KeyError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse({"opened_with": label})


async def get_media(request):
    account = request.query_params.get("account")
    if account and account not in request.app.state.layout.account_dirs():
        return error_response("unknown account", 404)
    return JSONResponse(await run_in_threadpool(request.app.state.media.listing, account))


def media_response(item, source, account_directory, download):
    headers = media.response_headers(item, download)
    if source["type"] == "pasted":
        return Response(media.read_pasted(source), media_type=item["mime"], headers=headers)
    path = media.file_path_for(item, source, account_directory)
    return FileResponse(path, media_type=media.served_type(item), headers=headers)


async def get_media_file(request):
    query = request.query_params
    found = await run_in_threadpool(request.app.state.media.find, query.get("id", ""))
    if found is None:
        return error_response("unknown item", 404)
    try:
        return await run_in_threadpool(media_response, *found, query.get("download") == "1")
    except media.MediaError as problem:
        return error_response(str(problem), 404)


def media_target(item, source, account_directory, action):
    if source["type"] != "file":
        raise ValueError("this item has no file on disk")
    path = media.file_path_for(item, source, account_directory)
    if action not in ("folder", "editor"):
        raise ValueError("unknown action")
    if action == "editor" and not media.safe_to_open(item, path):
        raise ValueError("this file type is not opened with an editor")
    return path


async def post_media_open(request):
    body = await request.json()
    state = request.app.state
    found = await run_in_threadpool(state.media.find, str(body.get("id", "")))
    if found is None:
        return error_response("unknown item", 404)
    try:
        path = media_target(*found, body.get("action"))
        if body["action"] == "editor":
            editor = body.get("editor", "default")
            label = external.open_in_editor(editor, path, state.layout.config_directory, state.desktop)
        else:
            label = external.open_folder(path.parent, state.desktop)
    except (ValueError, OSError) as problem:
        return error_response(str(problem), 400)
    return JSONResponse({"opened_with": label})


async def post_open_url(request):
    body = await request.json()
    url = str(body.get("url", ""))
    allowed = url.startswith((updates.PROJECT_URL_PREFIX, remotes.SESSION_LINK)) or url == updates.CONNECTORS_URL
    if not allowed:
        return error_response(
            "only links to the project on GitHub, the connector settings and sessions on claude.ai can be opened", 400
        )
    if not await run_in_threadpool(request.app.state.desktop.open_page, url):
        return error_response("no default browser found", 500)
    return JSONResponse({"opened": url})


async def get_workflows(request):
    state = request.app.state
    return JSONResponse(await run_in_threadpool(workflow_snapshot, state.layout, state.transcripts))


async def get_workflow_activity(request):
    """The full tool calls of one agent, from call number `since` on, for the IDE view."""
    query = request.query_params
    path = transcript_path(
        request.app.state.layout, query.get("account"), query.get("session"), query.get("run"), query.get("agent")
    )
    if path is None:
        return error_response("no such agent", 404)
    try:
        since = max(int(query.get("since", "0")), 0)
    except ValueError:
        return error_response("since must be a whole number", 400)
    return JSONResponse(await run_in_threadpool(request.app.state.activity.read, path, since))


async def get_workflow_changes(request):
    """The uncommitted changes in the folder of one running session. The folder comes from the session file."""
    query = request.query_params
    accounts = request.app.state.layout.account_dirs()
    if query.get("account") not in accounts:
        return error_response("no such session", 404)
    folder = find_session_folder(accounts[query["account"]], query.get("session"), process_is_alive)
    if folder is None:
        return error_response("no such session", 404)
    return JSONResponse(await run_in_threadpool(read_changes, folder))


def running_session_of(request, account, session_id):
    accounts = request.app.state.layout.account_dirs()
    if account not in accounts:
        return None
    return find_running_session(accounts[account], session_id, process_is_alive)


def terminal_backends(request):
    return app_backends(request.app)


def app_backends(app):
    state = app.state
    return build_backends(
        state.layout.config_directory,
        state.terminal_log_directory,
        state.terminal_run,
        state.environment_of,
        state.start_process,
    )


async def get_workflow_terminal(request):
    """Whether a terminal program holds the session, so the page can show or hide its Terminal button."""
    query = request.query_params
    document = running_session_of(request, query.get("account"), query.get("session"))
    if document is None:
        return error_response("no such session", 404)
    backend, _ = await run_in_threadpool(locate, document["pid"], terminal_backends(request))
    return JSONResponse({"available": backend is not None, "terminal": backend.label if backend else None})


async def post_workflow_terminal(request):
    body = await request.json()
    document = running_session_of(request, body.get("account"), body.get("session"))
    if document is None:
        return error_response("no such session", 404)
    backend, handle = await run_in_threadpool(locate, document["pid"], terminal_backends(request))
    jumped = backend is not None and await run_in_threadpool(backend.focus, handle)
    return JSONResponse({"jumped": jumped})


async def post_workflow_prompt(request):
    """Type a prompt into a running session through the terminal program that holds it."""
    body = await request.json()
    text = str(body.get("text", "")).strip()
    document = running_session_of(request, body.get("account"), body.get("session"))
    if document is None:
        return error_response("no such session", 404)
    if not text:
        return error_response("the prompt is empty", 400)
    backend, handle = await run_in_threadpool(locate, document["pid"], terminal_backends(request))
    if backend is None:
        return error_response("no terminal program holds this session", 409)
    sent = await run_in_threadpool(backend.send, handle, text)
    return JSONResponse({"sent": sent})


async def get_terminals(request):
    return JSONResponse(await run_in_threadpool(describe, terminal_backends(request)))


async def post_session_start(request):
    """Start a new Claude Code session of one account, in a directory, through the chosen backend."""
    body = await request.json()
    accounts = request.app.state.layout.account_dirs()
    account_directory = accounts.get(body.get("account"))
    directory = Path(str(body.get("directory", "")))
    backend = choose(terminal_backends(request), body.get("backend"))
    prompt = str(body.get("prompt", "")).strip()
    if account_directory is None or not directory.is_dir():
        return error_response("unknown account or directory", 400)
    if backend is None:
        return error_response("that terminal program is not available", 409)
    if backend.headless and not prompt:
        return error_response("a background session needs a prompt", 400)
    command = session_command(account_directory, prompt, backend.headless)
    started = await run_in_threadpool(backend.launch, command, directory)
    return JSONResponse({"started": started})


def live_sessions(app):
    """Every running session of every account, with its folder resolved, for the task board."""
    found = []
    for account, directory in app.state.layout.account_dirs().items():
        for document in running_sessions(directory, process_is_alive, Problems()):
            cwd = document.get("cwd") or ""
            folder = str(Path(cwd).resolve()) if cwd else ""
            found.append(
                {
                    "account": account,
                    "cwd": folder,
                    "sessionId": document["sessionId"],
                    "status": document.get("status", ""),
                }
            )
    return found


def launch_task(app, task):
    backend = choose(app_backends(app), task["backend"])
    account_directory = app.state.layout.account_dirs().get(task["account"])
    if backend is None or account_directory is None:
        return False
    return backend.launch(session_command(account_directory, task["prompt"], backend.headless), Path(task["worktree"]))


async def get_tasks(request):
    board = request.app.state.tasks
    tasks = await run_in_threadpool(board.tick)
    return JSONResponse({"tasks": tasks, "limit": board.limit})


async def post_task(request):
    body = await request.json()
    accounts = request.app.state.layout.account_dirs()
    directory = Path(str(body.get("directory", "")))
    prompt = str(body.get("prompt", "")).strip()
    if body.get("account") not in accounts or not directory.is_dir() or not prompt:
        return error_response("a task needs an account, a project folder and a prompt", 400)
    if choose(app_backends(request.app), body.get("backend")) is None:
        return error_response("that terminal program is not available", 409)
    if await run_in_threadpool(repository_root, directory, request.app.state.git) is None:
        return error_response("this project is not a git repository", 400)
    task = request.app.state.tasks.add(body["account"], directory, prompt, body["backend"])
    return JSONResponse({"task": task})


async def post_task_action(request):
    body = await request.json()
    board, task_id, action = request.app.state.tasks, str(body.get("id", "")), body.get("action")
    if action == "cancel":
        done = board.cancel(task_id)
    elif action in ("remove", "remove-worktree"):
        done = await run_in_threadpool(board.forget, task_id, action == "remove-worktree")
    else:
        return error_response("unknown action", 400)
    return JSONResponse({"done": done})


async def get_task_changes(request):
    """The changes of one task against its base commit. The folder comes from the stored task, not the request."""
    task = request.app.state.tasks.find(request.query_params.get("id", ""))
    if task is None or not task["worktree"] or not Path(task["worktree"]).is_dir():
        return error_response("no such task folder", 404)
    return JSONResponse(await run_in_threadpool(read_changes, task["worktree"], request.app.state.git, task["base"]))


async def get_workflow_comments(request):
    query = request.query_params
    document = running_session_of(request, query.get("account"), query.get("session"))
    if document is None:
        return error_response("no such session", 404)
    account_directory = request.app.state.layout.account_dirs()[query.get("account")]
    return JSONResponse(read_comments(account_directory, document["sessionId"]))


async def post_workflow_comment(request):
    body = await request.json()
    document = running_session_of(request, body.get("account"), body.get("session"))
    if document is None:
        return error_response("no such session", 404)
    account_directory = request.app.state.layout.account_dirs()[body["account"]]
    session_id = document["sessionId"]
    if body.get("action") in ("resolve", "reopen", "remove"):
        action = body["action"]
        done = update_comment(
            account_directory, session_id, body.get("id"), resolved=action == "resolve", remove=action == "remove"
        )
        if not done:
            return error_response("no such comment", 404)
        return JSONResponse(read_comments(account_directory, session_id))
    comment = add_comment(account_directory, session_id, body, document.get("cwd"))
    if comment is None:
        return error_response("this comment is empty or too long, or there are too many comments", 400)
    return JSONResponse(comment)


async def get_remotes(request):
    refresh = request.query_params.get("refresh") == "1"
    return JSONResponse(await run_in_threadpool(request.app.state.remotes.listing, refresh))


async def post_remote(request):
    body = await request.json()
    machine_id = str(body.get("machineId", "")).strip()
    if not machine_id:
        return error_response("a remote needs a machine id", 400)
    request.app.state.remotes.save_remote(machine_id, body.get("label", ""), body.get("enabled", True))
    return JSONResponse(await run_in_threadpool(request.app.state.remotes.listing))


def remote_target(request, body):
    board = request.app.state.remotes
    return board.ssh_target(str(body.get("machineId", "")), str(body.get("sessionId", "")))


async def post_remote_terminal(request):
    """Open a local terminal that attaches to the screen session of a session on an ssh remote."""
    body = await request.json()
    target = await run_in_threadpool(remote_target, request, body)
    if target is None:
        return error_response("this session is not on an ssh remote, or it does not run in a screen session", 404)
    backends = [backend for backend in terminal_backends(request) if backend.available() and not backend.headless]
    if not backends:
        return error_response("no terminal program is available to open the session in", 409)
    entry, screen = target
    opened = await run_in_threadpool(backends[0].launch, ssh_remotes.attach_command(entry, screen), Path.home())
    return JSONResponse({"opened": opened, "terminal": backends[0].label})


async def post_remote_prompt(request):
    """Type a prompt into a session on an ssh remote, through its screen session."""
    body = await request.json()
    target = await run_in_threadpool(remote_target, request, body)
    if target is None:
        return error_response("this session is not on an ssh remote, or it does not run in a screen session", 404)
    entry, screen = target
    sent = await run_in_threadpool(
        ssh_remotes.send_prompt, entry, screen, body.get("text", ""), request.app.state.remotes.ssh_run
    )
    return JSONResponse({"sent": sent})


async def post_remote_forget(request):
    body = await request.json()
    request.app.state.remotes.forget_remote(str(body.get("machineId", "")))
    return JSONResponse(await run_in_threadpool(request.app.state.remotes.listing))


async def get_accounts(request):
    return JSONResponse(request.app.state.layout.account_names())


def create_app(layout, trash_root, allowed_hosts, usage_cache=None, updater=None, desktop=None):
    """Without an updater the app never talks to GitHub: the command line passes a real one."""
    routes = [
        Route("/", index_page),
        Route("/api/accounts", get_accounts),
        Route("/api/workflows/comments", get_workflow_comments),
        Route("/api/workflows/comments", post_workflow_comment, methods=["POST"]),
        Route("/api/revision", get_revision),
        Route("/api/editors", get_editors),
        Route("/api/open-external", post_open_external, methods=["POST"]),
        Route("/api/open-url", post_open_url, methods=["POST"]),
        Route("/api/media", get_media),
        Route("/api/media/file", get_media_file),
        Route("/api/media/open", post_media_open, methods=["POST"]),
        Route("/api/notes", list_notes),
        Route("/api/note", get_note),
        Route("/api/note", put_note, methods=["PUT"]),
        Route("/api/share", post_share, methods=["POST"]),
        Route("/api/unshare", post_unshare, methods=["POST"]),
        Route("/api/delete", post_delete, methods=["POST"]),
        Route("/api/sync", post_sync, methods=["POST"]),
        Route("/api/health", get_health),
        Route("/api/health/fix-index", post_fix_index, methods=["POST"]),
        Route("/api/cleanup", get_cleanup),
        Route("/api/projects", list_projects),
        Route("/api/project", get_project),
        Route("/api/inventory", get_inventory),
        Route("/api/usage", get_usage),
        Route("/api/workflows", get_workflows),
        Route("/api/workflows/activity", get_workflow_activity),
        Route("/api/workflows/changes", get_workflow_changes),
        Route("/api/workflows/terminal", get_workflow_terminal),
        Route("/api/workflows/terminal", post_workflow_terminal, methods=["POST"]),
        Route("/api/workflows/prompt", post_workflow_prompt, methods=["POST"]),
        Route("/api/terminals", get_terminals),
        Route("/api/remotes", get_remotes),
        Route("/api/remotes", post_remote, methods=["POST"]),
        Route("/api/remotes/forget", post_remote_forget, methods=["POST"]),
        Route("/api/remotes/terminal", post_remote_terminal, methods=["POST"]),
        Route("/api/remotes/prompt", post_remote_prompt, methods=["POST"]),
        Route("/api/tasks", get_tasks),
        Route("/api/tasks", post_task, methods=["POST"]),
        Route("/api/tasks/action", post_task_action, methods=["POST"]),
        Route("/api/tasks/changes", get_task_changes),
        Route("/api/sessions/start", post_session_start, methods=["POST"]),
        Route("/api/tools/remove", post_remove_tool, methods=["POST"]),
        Route("/api/about", get_about),
        Route("/api/update", post_update, methods=["POST"]),
        Route("/api/restart", post_restart, methods=["POST"]),
        Route("/api/file", get_file),
        Route("/api/file", put_file, methods=["PUT"]),
        Route("/api/merge", post_merge, methods=["POST"]),
        Route("/api/skill/preview", post_skill_preview, methods=["POST"]),
        Route("/api/skill", post_skill, methods=["POST"]),
        Mount("/static", StaticFiles(directory=STATIC_DIRECTORY)),
    ]
    middleware = [Middleware(LocalOnlyMiddleware, allowed_hosts=set(allowed_hosts))]
    app = Starlette(routes=routes, middleware=middleware)
    app.state.layout = layout
    app.state.trash_root = Path(trash_root)
    app.state.last_request = time.monotonic()
    app.state.scan_cache = None
    app.state.revision = None
    app.state.updater = updater or updates.offline()
    app.state.desktop = desktop or external.Desktop()
    app.state.transcripts = TranscriptReader()
    app.state.media = media.MediaIndex(layout)
    app.state.activity = ActivityReader()
    app.state.terminal_run = run_command
    app.state.environment_of = read_environment
    app.state.start_process = start_detached
    app.state.terminal_log_directory = legacy.folder("STATE") / "sessions"
    app.state.git = run_git
    app.state.tasks = TaskBoard(
        legacy.folder("STATE") / "tasks.json",
        legacy.folder("DATA") / "worktrees",
        lambda: live_sessions(app),
        lambda task: launch_task(app, task),
    )
    app.state.remotes = remotes.RemoteBoard(
        layout, legacy.folder("STATE") / "remotes.json", enabled=not legacy.environment("NO_REMOTES")
    )
    app.state.usage = usage.UsageIndex(layout, usage_cache)
    return app

"""The files and images that were shared with Claude, or that Claude made or downloaded.

Five origins, found in every account folder:

- shared: files in `uploads/<session>/` and `paste-cache/`
- pasted: base64 images inside user messages of a transcript
- screenshot: inline images that a tool returned, and image files in a `.playwright-mcp` folder or with a
  screenshot name
- created: files that the Write tool wrote, when the file still exists and has a media type
- downloaded: files that a `curl`, `wget` or `gh release download` command wrote, when the file still exists

An item id is a hash. The server only opens a file that it finds again through its own index, never a path
from a request. A transcript is read once, and again from its old end when it grows.
"""

import base64
import binascii
import hashlib
import os
import re
import threading
import time
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import quote

from hub_for_claude.media_downloads import download_paths
from hub_for_claude.workflows.reading import milliseconds, parse_line
from hub_for_claude.workflows.session_changes import is_secret_file

ITEM_LIMIT = 2000
CACHE_CONTROL = "private, max-age=60"
SANDBOX_POLICY = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'"
FRAME_POLICY = "frame-ancestors 'self'"
KIND_EXTENSIONS = {
    "image": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif", ".svg"),
    "pdf": (".pdf",),
    "text": (".txt", ".md", ".csv", ".tsv", ".json", ".log", ".html", ".htm", ".yaml", ".yml"),
    "video": (".mp4", ".webm", ".mov", ".mkv"),
    "audio": (".mp3", ".wav", ".ogg", ".m4a", ".flac"),
}
MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".log": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".yaml": "text/yaml",
    ".yml": "text/yaml",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
}
PASTED_MIME_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}
CREATED_EXTENSIONS = {
    extension
    for kind in ("image", "pdf", "video", "audio")
    for extension in KIND_EXTENSIONS[kind]
} | {".md", ".html", ".htm", ".csv", ".txt", ".zip", ".tar", ".gz", ".tgz", ".7z"}
DOWNLOADED_EXTENSIONS = CREATED_EXTENSIONS | set(KIND_EXTENSIONS["text"]) | {".bz2", ".xz"}
SECRET_NAME_PATTERNS = (
    ".netrc",
    "_netrc",
    ".npmrc",
    ".pypirc",
    ".pgpass",
    ".git-credentials",
    ".claude.json",
    ".credentials.json",
    "*credentials*",
    "*secret*",
    "*token*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.kdbx",
    "*.jks",
    "*.keystore",
    "id_rsa*",
    "id_dsa*",
    "id_ed25519*",
    "id_ecdsa*",
    ".env",
    ".env.*",
)
SECRET_FOLDERS = {".ssh", ".aws", ".gnupg", ".kube", ".docker", ".password-store", ".mozilla"}
SECRET_SUBPATHS = ("/.config/gh/", "/.config/gcloud/", "/.config/git/")
ACCOUNT_SHARED_FOLDERS = {"uploads", "paste-cache"}
OPENABLE_KINDS = {"image", "pdf", "text", "video", "audio"}
RUNNABLE_EXTENSIONS = {".desktop", ".sh", ".jar", ".appimage", ".run", ".bin", ".html", ".htm", ".svg"}
ID_PATTERN = re.compile(r"[0-9a-f]{24}")
LINE_LIMIT = 20 * 1024 * 1024
MISS_INTERVAL = 2.0
SCREENSHOT_NAME = re.compile(r"screen[-_ ]?shot|screen[-_ ]?cap|^capture", re.IGNORECASE)
PLAYWRIGHT_PATH = re.compile(r"""\.playwright-mcp/[^\s"'\\)(]{1,200}?\.(?:png|jpe?g|webp)""", re.IGNORECASE)
PATH_CHARACTERS = re.compile(r"""[^\s"'\\)(]*\Z""")
PREFIX_LIMIT = 400
MARKERS = (b'"base64"', b'"name":"Write"', b'"name":"Bash"', b".playwright-mcp", b"take_screenshot", b"screenshot")


class MediaError(ValueError):
    pass


def extension_of(name):
    return Path(name).suffix.lower()


def kind_of(name):
    extension = extension_of(name)
    for kind, extensions in KIND_EXTENSIONS.items():
        if extension in extensions:
            return kind
    return "other"


def mime_of(name):
    return MIME_TYPES.get(extension_of(name), "application/octet-stream")


def served_type(item):
    """Text is served as plain text, so a browser never runs a script from it. Html is sandboxed instead."""
    if item["mime"] == "text/html":
        return "text/html; charset=utf-8"
    if item["kind"] == "text":
        return "text/plain; charset=utf-8"
    return item["mime"]


def needs_sandbox(item):
    return item["kind"] == "text" or item["mime"] == "image/svg+xml"


def outside_shared_folders(rest):
    return not (len(rest) >= 2 and rest[0] in ACCOUNT_SHARED_FOLDERS)


def is_account_internal(parts):
    """True for a file inside a `.claude` folder that is not an upload or a pasted file."""
    if ".claude" not in parts:
        return False
    rest = parts[parts.index(".claude") + 1 :]
    return outside_shared_folders(rest[2:] if rest[:1] == ("accounts",) else rest)


def is_secret_path(path):
    path = Path(path)
    names = tuple(part.lower() for part in path.parts)
    text = path.as_posix().lower() + "/"
    return (
        is_secret_file(Path(path.name.lower()))
        or any(fnmatch(path.name.lower(), pattern) for pattern in SECRET_NAME_PATTERNS)
        or any(name in SECRET_FOLDERS for name in names)
        or any(subpath in text for subpath in SECRET_SUBPATHS)
        or is_account_internal(names)
    )


def is_account_file(path, directory):
    """True when the path is in an account folder, outside `uploads/` and `paste-cache/`."""
    try:
        relative = Path(path).resolve().relative_to(Path(directory).resolve())
    except ValueError:
        return False
    return outside_shared_folders(relative.parts)


def usable_file(path):
    """The stat result of a plain, non secret file, or None. A link is never followed."""
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file():
            return None
        resolved = path.resolve()
        if is_secret_path(path) or is_secret_path(resolved):
            return None
        return path.stat()
    except OSError:
        return None


def safe_to_open(item, path):
    """Only files that a viewer shows are handed to the desktop opener. A program or a script never is."""
    if item["kind"] not in OPENABLE_KINDS or extension_of(item["name"]) in RUNNABLE_EXTENSIONS:
        return False
    try:
        return not Path(path).stat().st_mode & 0o111
    except OSError:
        return False


def make_id(account, key):
    return hashlib.sha256(f"{account}\0{key}".encode("utf-8")).hexdigest()[:24]


def looks_like_screenshot(path):
    path = Path(path)
    return kind_of(path.name) == "image" and (
        ".playwright-mcp" in path.parts or SCREENSHOT_NAME.search(path.name) is not None
    )


def resolve_path(text, folder):
    if not isinstance(text, str) or not text or "$" in text:
        return None
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        if not folder:
            return None
        path = Path(folder) / path
    return os.path.normpath(path)


def file_record(path, origin, context):
    return {"type": "file", "origin": origin, "path": path, **context}


def pasted_record(block, key, origin, offset, state, context):
    source = block.get("source")
    if not isinstance(source, dict) or source.get("type") != "base64":
        return []
    if source.get("media_type") not in PASTED_MIME_TYPES or not isinstance(source.get("data"), str):
        return []
    state["images"] += 1
    extension = PASTED_MIME_TYPES[source["media_type"]]
    return [
        {
            "type": "pasted",
            "origin": origin,
            "offset": offset,
            "key": key,
            "mime": source["media_type"],
            "size": len(source["data"]) * 3 // 4,
            "name": f"{origin}-{context['session'][:8]}-{state['images']}{extension}",
            **context,
        }
    ]


def screenshot_tool(block):
    name = str(block.get("name", ""))
    arguments = block.get("input") if isinstance(block.get("input"), dict) else {}
    return "screenshot" in (name + str(arguments.get("action", ""))).lower()


def image_records(content, offset, state, context):
    records = []
    for index, block in enumerate(content):
        if not isinstance(block, dict):
            continue
        if block.get("type") == "image":
            records += pasted_record(block, str(index), "pasted", offset, state, context)
        from_screenshot = block.get("tool_use_id") in state["screenshot_tools"]
        inner = block.get("content") if block.get("type") == "tool_result" and from_screenshot else None
        for inner_index, part in enumerate(inner if isinstance(inner, list) else []):
            if isinstance(part, dict) and part.get("type") == "image":
                key = f"{index}.{inner_index}"
                records += pasted_record(part, key, "screenshot", offset, state, context)
    return records


def written_record(arguments, context):
    path = resolve_path(arguments.get("file_path"), context["cwd"])
    if path is None or extension_of(path) not in CREATED_EXTENSIONS:
        return []
    return [file_record(path, "screenshot" if looks_like_screenshot(path) else "created", context)]


def command_records(arguments, context):
    command = arguments.get("command")
    records = []
    for path in download_paths(command, context["cwd"]):
        origin = "screenshot" if looks_like_screenshot(path) else "downloaded"
        records.append(file_record(path, origin, context))
    return records


def screenshot_tool_records(arguments, context):
    name = arguments.get("filename")
    if not isinstance(name, str):
        return []
    folder = context["cwd"]
    candidates = [resolve_path(name, folder)]
    if folder:
        candidates.append(resolve_path(name, f"{folder}/.playwright-mcp"))
    return [file_record(path, "screenshot", context) for path in candidates if path and kind_of(path) == "image"]


def tool_records(block, context):
    arguments = block.get("input") if isinstance(block.get("input"), dict) else {}
    name = str(block.get("name", ""))
    if name == "Write":
        return written_record(arguments, context)
    if name == "Bash":
        return command_records(arguments, context)
    if name.endswith("take_screenshot"):
        return screenshot_tool_records(arguments, context)
    return []


def prefix_of(text, match):
    """The folder part in front of `.playwright-mcp/`, when the path in the text is absolute or relative."""
    before = text[max(0, match.start() - PREFIX_LIMIT) : match.start()]
    return PATH_CHARACTERS.search(before).group(0)


def playwright_records(text, context):
    if ".playwright-mcp" not in text:
        return []
    paths = {
        resolve_path(prefix_of(text, match) + match.group(0), context["cwd"])
        for match in PLAYWRIGHT_PATH.finditer(text)
    }
    return [file_record(path, "screenshot", context) for path in sorted(path for path in paths if path)]


def entry_records(entry, text, offset, state, context):
    message = entry.get("message") if isinstance(entry.get("message"), dict) else {}
    content = message.get("content") if isinstance(message.get("content"), list) else []
    records = []
    if entry.get("type") == "user":
        records += image_records(content, offset, state, context)
    if entry.get("type") == "assistant":
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                if screenshot_tool(block):
                    state["screenshot_tools"].add(block.get("id"))
                records += tool_records(block, context)
    return records + playwright_records(text, context)


def read_line(raw, offset, state, path):
    text = raw.decode("utf-8", errors="replace")
    entry = parse_line(text)
    if entry is None:
        return
    state["cwd"] = entry.get("cwd") if isinstance(entry.get("cwd"), str) else state["cwd"]
    context = {"cwd": state["cwd"], "session": path.stem, "at": milliseconds(entry.get("timestamp")) or 0}
    state["records"] += entry_records(entry, text, offset, state, context)


def new_state():
    return {"offset": 0, "size": -1, "mtime_ns": -1, "records": [], "cwd": "", "images": 0, "screenshot_tools": set()}


def next_line(handle, limit=LINE_LIMIT):
    """(line, length, complete). The text of a line over the limit is dropped, so it never sits in memory."""
    raw = handle.readline(limit + 1)
    if len(raw) <= limit or raw.endswith(b"\n"):
        return raw, len(raw), raw.endswith(b"\n")
    length = len(raw)
    while True:
        chunk = handle.readline(limit)
        length += len(chunk)
        if not chunk or chunk.endswith(b"\n"):
            return b"", length, chunk.endswith(b"\n")


def scan_transcript(path, state):
    """Read the whole lines that were added since the last read. A line without its newline waits."""
    with path.open("rb") as handle:
        handle.seek(state["offset"])
        while True:
            raw, length, complete = next_line(handle)
            if not complete:
                break
            offset = state["offset"]
            state["offset"] += length
            if any(marker in raw for marker in MARKERS):
                read_line(raw, offset, state, path)


def transcript_records(path, cache):
    try:
        stat = path.stat()
    except OSError:
        return []
    state = cache.get(path)
    if state is None or stat.st_size < state["offset"]:
        state = cache[path] = new_state()
    if (stat.st_size, stat.st_mtime_ns) != (state["size"], state["mtime_ns"]):
        try:
            scan_transcript(path, state)
        except OSError:
            return state["records"]
        state["size"], state["mtime_ns"] = stat.st_size, stat.st_mtime_ns
    return state["records"]


def transcript_paths(directory):
    return sorted(Path(directory).glob("projects/*/*.jsonl"))


def drop_stale(cache, paths):
    for path in set(cache) - set(paths):
        del cache[path]


def shared_records(directory):
    uploads = sorted(Path(directory).glob("uploads/*/*"))
    pasted = sorted(Path(directory).glob("paste-cache/*"))
    records = [file_record(str(path), "shared", {"cwd": "", "session": path.parent.name, "at": 0}) for path in uploads]
    return records + [file_record(str(path), "shared", {"cwd": "", "session": "", "at": 0}) for path in pasted]


def folder_records(folders, known):
    records = []
    for folder in sorted(folders):
        for path in sorted(Path(folder, ".playwright-mcp").glob("*")):
            if kind_of(path.name) == "image" and str(path) not in known:
                records.append(file_record(str(path), "screenshot", {"cwd": folder, "session": "", "at": 0}))
    return records


def session_folders(records):
    return {record["session"]: record["cwd"] for record in records if record["cwd"]}


def file_allowed(record, name):
    if record["origin"] == "created":
        return extension_of(name) in CREATED_EXTENSIONS
    if record["origin"] == "screenshot":
        return kind_of(name) == "image"
    if record["origin"] == "downloaded":
        return extension_of(name) in DOWNLOADED_EXTENSIONS
    return True


def project_of(record, sessions):
    folder = record["cwd"] or sessions.get(record["session"], "")
    return Path(folder).name if folder else ""


def file_item(account, directory, record, sessions):
    path = Path(record["path"])
    stat = usable_file(path)
    if stat is None or not file_allowed(record, path.name) or is_account_file(path, directory):
        return None
    if record["origin"] == "shared" and not path.resolve().is_relative_to(Path(directory).resolve()):
        return None
    item = {
        "id": make_id(account, record["path"]),
        "name": path.name,
        "kind": kind_of(path.name),
        "origin": record["origin"],
        "account": account,
        "project": project_of(record, sessions),
        "session": record["session"],
        "path": record["path"],
        "mime": mime_of(path.name),
        "size": stat.st_size,
        "at": record["at"] or int(stat.st_mtime * 1000),
    }
    return item, {"type": "file", "account": account, "path": record["path"], "origin": record["origin"]}


def pasted_item(account, transcript, record, sessions):
    key = f"{transcript}|{record['offset']}|{record['key']}"
    item = {
        "id": make_id(account, key),
        "name": record["name"],
        "kind": "image",
        "origin": record["origin"],
        "account": account,
        "project": project_of(record, sessions),
        "session": record["session"],
        "path": "",
        "mime": record["mime"],
        "size": record["size"],
        "at": record["at"],
    }
    source = {
        "type": "pasted",
        "account": account,
        "transcript": str(transcript),
        "offset": record["offset"],
        "key": record["key"],
    }
    return item, source


def record_item(account, directory, record, sessions):
    if record["type"] == "pasted":
        return pasted_item(account, record["transcript"], record, sessions)
    return file_item(account, directory, record, sessions)


def account_records(directory, cache):
    paths = transcript_paths(directory)
    drop_stale(cache, paths)
    records = []
    for path in paths:
        records += [dict(record, transcript=path) for record in transcript_records(path, cache)]
    return records


def newest_records(records):
    """One record for each file, the one with the newest time. The first record wins a tie."""
    kept = {}
    for position, record in enumerate(records):
        key = ("file", record["path"]) if record["type"] == "file" else ("pasted", position)
        if key not in kept or record["at"] > kept[key]["at"]:
            kept[key] = record
    return list(kept.values())


def account_items(account, directory, cache):
    """Every item of one account, as {id: (item, source)}."""
    records = account_records(directory, cache)
    sessions = session_folders(records)
    known = {record["path"] for record in records if record["type"] == "file"}
    records += folder_records(set(sessions.values()), known) + shared_records(directory)
    found = {}
    for record in newest_records(records):
        built = record_item(account, directory, record, sessions)
        if built is not None and built[0]["id"] not in found:
            found[built[0]["id"]] = built
    return found


def whole_line(handle, limit=LINE_LIMIT):
    raw = handle.readline(limit + 1)
    if len(raw) > limit:
        raise MediaError("this image is too large")
    return raw.decode("utf-8", errors="replace")


def read_pasted(source):
    """Decode one image block from its transcript line. The offset and block key come from the index."""
    try:
        with Path(source["transcript"]).open("rb") as handle:
            handle.seek(source["offset"])
            raw = whole_line(handle)
            entry = parse_line(raw)
        blocks = entry["message"]["content"]
        outer, _, inner = source["key"].partition(".")
        block = blocks[int(outer)]
        block = block["content"][int(inner)] if inner else block
        if block["type"] != "image" or block["source"]["media_type"] not in PASTED_MIME_TYPES:
            raise MediaError("this item is not an image")
        return base64.b64decode(block["source"]["data"], validate=True)
    except MediaError:
        raise
    except (OSError, KeyError, IndexError, TypeError, ValueError, binascii.Error) as problem:
        raise MediaError("this image is not in the transcript any more") from problem


def file_path_for(item, source, account_directory):
    """The path to send, after the same checks as when the item was indexed."""
    path = Path(source["path"])
    record = {"origin": source["origin"], "path": source["path"]}
    if usable_file(path) is None or not file_allowed(record, path.name) or is_account_file(path, account_directory):
        raise MediaError("this file is not available any more")
    if source["origin"] == "shared" and not path.resolve().is_relative_to(Path(account_directory).resolve()):
        raise MediaError("this file is not available any more")
    return path


def response_headers(item, download=False):
    headers = {"Cache-Control": CACHE_CONTROL, "X-Content-Type-Options": "nosniff"}
    sandboxed = needs_sandbox(item) or item["mime"] == "text/html"
    headers["Content-Security-Policy"] = SANDBOX_POLICY if sandboxed else FRAME_POLICY
    if download:
        headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(item["name"], safe="")
    return headers


def sort_and_cap(items):
    ordered = sorted(items, key=lambda item: item["at"], reverse=True)
    return ordered[:ITEM_LIMIT], max(0, len(ordered) - ITEM_LIMIT)


class MediaIndex:
    """Builds the item list and finds an item again by id. Safe to call from several threads."""

    def __init__(self, layout, clock=time.monotonic):
        self.layout = layout
        self.clock = clock
        self.last_miss = None
        self.lock = threading.Lock()
        self.caches = {}
        self.found = {}

    def refresh(self, names):
        accounts = self.layout.account_dirs()
        for name in names:
            self.found[name] = account_items(name, accounts[name], self.caches.setdefault(name, {}))
        for name in set(self.found) - set(accounts):
            del self.found[name]

    def listing(self, account=None):
        names = sorted(self.layout.account_dirs())
        selected = [account] if account in names else names
        with self.lock:
            self.refresh(selected)
            items = [built[0] for name in selected for built in self.found[name].values()]
        shown, omitted = sort_and_cap(items)
        return {"items": shown, "omitted": omitted, "accounts": names}

    def lookup(self, item_id):
        for found in self.found.values():
            if item_id in found:
                return found[item_id]
        return None

    def rebuild_allowed(self):
        now = self.clock()
        if self.last_miss is not None and now - self.last_miss < MISS_INTERVAL:
            return False
        self.last_miss = now
        return True

    def find(self, item_id):
        """Return (item, source, account directory) from the index, or None.

        An id with a wrong shape is refused at once. A miss rebuilds the index, at most once in a few seconds.
        """
        if not isinstance(item_id, str) or ID_PATTERN.fullmatch(item_id) is None:
            return None
        with self.lock:
            built = self.lookup(item_id)
            if built is None and self.rebuild_allowed():
                self.refresh(sorted(self.layout.account_dirs()))
                built = self.lookup(item_id)
            if built is None:
                return None
            directory = self.layout.account_dirs().get(built[0]["account"])
            return None if directory is None else (built[0], built[1], directory)

"""Keep shared memory notes in one bank and link them into every account.

A note is shared when its front matter has metadata.scope set to shared.
Shared notes live once in the bank. Each account holds a symlink to them.
Notes without the flag never leave their account.
"""

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from hub_for_claude import legacy
from hub_for_claude.notes import (
    is_shared_file,
    parse_text,
    read_text,
    set_scope_in_text,
)

INDEX_NAME = "MEMORY.md"
SECTION_START = "<!-- memory-bank:start -->"
SECTION_END = "<!-- memory-bank:end -->"
SECTION_TITLE = "## Shared (both accounts)"
SHARED_ACCOUNT = "shared"
GENERIC_SLUG = "generic"
GENERIC_INTRODUCTION = (
    "# Generic notes\n\nThese notes apply to every project. Read a note when its line is relevant."
)
GIT_IDENTITY = ["-c", "user.name=memory-bank", "-c", "user.email=memory-bank@localhost"]
REMOTE_TIMEOUT_SECONDS = 60


@dataclass
class Report:
    changes: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    remote: bool = False

    def change(self, message):
        self.changes.append(message)

    def warn(self, message):
        self.warnings.append(message)

    def merge(self, other):
        self.changes.extend(other.changes)
        self.warnings.extend(other.warnings)


@dataclass
class Layout:
    """Where the notes live.

    Three set-ups are found by themselves: several accounts under `<root>/accounts/<name>/`,
    one account directly in `<root>` (the usual `~/.claude`), or accounts named by hand.
    """

    claude_root: Path
    explicit_accounts: dict = field(default_factory=dict)
    config_directory: Path = field(default_factory=lambda: legacy.folder("CONFIG"))

    @property
    def accounts_root(self):
        return self.claude_root / "accounts"

    def account_dirs(self):
        if self.explicit_accounts:
            return {name: Path(path) for name, path in sorted(self.explicit_accounts.items())}
        if self.accounts_root.is_dir():
            found = {path.name: path for path in sorted(self.accounts_root.iterdir()) if (path / "projects").is_dir()}
            if found:
                return found
        if (self.claude_root / "projects").is_dir():
            return {"default": self.claude_root}
        return {}

    def account_dir(self, account):
        return self.account_dirs()[account]

    def can_share(self):
        return len(self.account_dirs()) >= 2

    @property
    def bank_root(self):
        return self.claude_root / "shared" / "memory-bank"

    def account_names(self):
        return list(self.account_dirs())

    def memory_dir(self, account, slug):
        return self.account_dir(account) / "projects" / slug / "memory"

    def bank_dir(self, slug):
        return self.bank_root / slug

    def account_slugs(self, account):
        projects = self.account_dir(account) / "projects"
        return sorted(path.name for path in projects.iterdir() if (path / "memory").is_dir())

    def bank_slugs(self):
        if not self.bank_root.is_dir():
            return []
        return sorted(
            path.name
            for path in self.bank_root.iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )

    def all_slugs(self):
        slugs = set(self.bank_slugs())
        for account in self.account_names():
            slugs.update(self.account_slugs(account))
        return sorted(slugs)


def note_files(directory):
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.glob("*.md") if path.name != INDEX_NAME)


def points_into_bank(layout, path):
    if not path.is_symlink():
        return False
    return path.resolve().is_relative_to(layout.bank_root.resolve())


def local_notes(layout, memory_dir):
    return [
        path
        for path in note_files(memory_dir)
        if not path.is_symlink() and not points_into_bank(layout, path)
    ]


def move_into_bank(path, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(target))


def absorb_collision(layout, account, slug, path, target, report):
    if path.read_bytes() == target.read_bytes():
        path.unlink()
        return
    if path.stat().st_mtime_ns > target.stat().st_mtime_ns:
        move_into_bank(path, target)
        report.change(f"{slug}/{path.name}: newer edit from {account} replaced the bank copy")
        return
    conflict = layout.bank_dir(slug) / f"{path.stem}.from-{account}.md"
    move_into_bank(path, conflict)
    report.warn(f"{slug}/{path.name}: differs from the bank copy, kept as {conflict.name}")


def absorb_note(layout, account, slug, path, report):
    target = layout.bank_dir(slug) / path.name
    if target.exists():
        absorb_collision(layout, account, slug, path, target, report)
        return
    move_into_bank(path, target)
    report.change(f"{slug}/{path.name}: moved from {account} into the bank")


def absorb_shared_notes(layout, account, slug, report):
    memory_dir = layout.memory_dir(account, slug)
    flagged = [path for path in local_notes(layout, memory_dir) if is_shared_file(path)]
    for path in flagged:
        absorb_note(layout, account, slug, path, report)


def link_bank_note(memory_dir, bank_note, account, report):
    entry = memory_dir / bank_note.name
    if entry.is_symlink() and entry.resolve() == bank_note.resolve():
        return
    if entry.is_symlink():
        entry.unlink()
    if entry.exists():
        report.warn(f"{account}/{bank_note.name}: a local note has the same name, not linked")
        return
    memory_dir.mkdir(parents=True, exist_ok=True)
    entry.symlink_to(bank_note.resolve())
    report.change(f"{account}/{bank_note.name}: linked to the bank")


def link_bank_notes(layout, account, slug, report):
    memory_dir = layout.memory_dir(account, slug)
    for bank_note in note_files(layout.bank_dir(slug)):
        link_bank_note(memory_dir, bank_note, account, report)


def remove_dangling_links(layout, account, slug, report):
    memory_dir = layout.memory_dir(account, slug)
    if not memory_dir.is_dir():
        return
    dangling = [
        path
        for path in memory_dir.iterdir()
        if path.is_symlink() and not path.exists() and points_into_bank(layout, path)
    ]
    for path in dangling:
        path.unlink()
        report.change(f"{account}/{path.name}: removed link to a note that left the bank")


def warn_unflagged(layout, slug, report):
    for bank_note in note_files(layout.bank_dir(slug)):
        if not is_shared_file(bank_note):
            report.warn(f"{slug}/{bank_note.name}: in the bank but not flagged scope: shared")


def index_line(note_path):
    parsed = parse_text(read_text(note_path))
    name = parsed.front_matter.get("name", note_path.stem)
    description = " ".join(str(parsed.front_matter.get("description", "")).split())
    suffix = f" - {description}" if description else ""
    return f"- [{name}]({note_path.name}){suffix}"


def strip_managed_section(text):
    pattern = re.compile(
        rf"\n*{re.escape(SECTION_START)}.*?{re.escape(SECTION_END)}\n*", re.DOTALL
    )
    return pattern.sub("\n\n", text).rstrip("\n")


def is_blank_or_heading(line):
    return not line.strip() or line.startswith("#")


def entry_removal_range(lines, index):
    start = index
    end = index + 1
    heading_before = index > 0 and lines[index - 1].startswith("## ")
    nothing_after = end >= len(lines) or is_blank_or_heading(lines[end])
    if heading_before and nothing_after:
        start = index - 1
    return start, end


def remove_entry_lines(text, filename):
    lines = text.split("\n")
    markers = (f"]({filename})", f"](./{filename})")
    while True:
        found = [index for index, line in enumerate(lines) if any(marker in line for marker in markers)]
        if not found:
            return "\n".join(lines)
        start, end = entry_removal_range(lines, found[0])
        del lines[start:end]


def build_section(entries):
    return "\n".join([SECTION_START, SECTION_TITLE, "", *entries, SECTION_END])


def render_index(text, shared_notes):
    if not shared_notes and SECTION_START not in text:
        return text
    text = strip_managed_section(text)
    for note in shared_notes:
        text = remove_entry_lines(text, note.name)
    if not shared_notes:
        return text.rstrip("\n") + "\n" if text.strip() else ""
    section = build_section([index_line(note) for note in shared_notes])
    prefix = text.rstrip("\n")
    return (prefix + "\n\n" if prefix else "") + section + "\n"


def rewrite_index(layout, account, slug, report):
    memory_dir = layout.memory_dir(account, slug)
    if not memory_dir.is_dir():
        return
    index_path = memory_dir / INDEX_NAME
    current = read_text(index_path) if index_path.exists() else ""
    linked = [path for path in note_files(memory_dir) if points_into_bank(layout, path)]
    updated = render_index(current, linked)
    if updated == current or (not updated and not index_path.exists()):
        return
    index_path.write_text(updated, encoding="utf-8")
    report.change(f"{account}/{slug}: index updated")


def display_location(path):
    """Write a path below the home folder with ~, so that one index is right on every machine."""
    try:
        return f"~/{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)


def generic_line(note_path):
    return index_line(note_path).replace(f"]({note_path.name})", f"]({display_location(note_path)})", 1)


def rewrite_generic_index(layout, report):
    """List the generic notes in one index. An instruction file can import it, so every project sees them."""
    directory = layout.bank_dir(GENERIC_SLUG)
    notes = note_files(directory)
    index_path = directory / INDEX_NAME
    if not notes and not index_path.exists():
        return
    updated = "\n".join([GENERIC_INTRODUCTION, "", *[generic_line(note) for note in notes]]).rstrip("\n") + "\n"
    if index_path.exists() and read_text(index_path) == updated:
        return
    directory.mkdir(parents=True, exist_ok=True)
    index_path.write_text(updated, encoding="utf-8")
    report.change(f"{GENERIC_SLUG}: index updated")


def sync_slug(layout, slug, report):
    if slug == GENERIC_SLUG:
        rewrite_generic_index(layout, report)
        warn_unflagged(layout, slug, report)
        return
    accounts = layout.account_names()
    for account in accounts:
        absorb_shared_notes(layout, account, slug, report)
    for account in accounts:
        remove_dangling_links(layout, account, slug, report)
        link_bank_notes(layout, account, slug, report)
        rewrite_index(layout, account, slug, report)
    warn_unflagged(layout, slug, report)


def sync_all(layout):
    report = Report()
    for slug in layout.all_slugs():
        sync_slug(layout, slug, report)
    commit_bank(layout, "sync", report)
    return report


def run_git(layout, arguments):
    return subprocess.run(
        ["git", *GIT_IDENTITY, "-C", str(layout.bank_root), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )


def ensure_repository(layout):
    if (layout.bank_root / ".git").exists():
        return
    layout.bank_root.mkdir(parents=True, exist_ok=True)
    run_git(layout, ["init", "-q"])


def commit_bank(layout, message, report):
    if not layout.bank_root.is_dir():
        return
    ensure_repository(layout)
    run_git(layout, ["add", "-A"])
    if not run_git(layout, ["status", "--porcelain"]).stdout.strip():
        return
    result = run_git(layout, ["commit", "-q", "-m", message])
    if result.returncode != 0:
        report.warn(f"git commit failed: {result.stderr.strip()}")


def bank_has_remote(layout):
    """True when the bank is its own repository and its branch tracks a remote branch."""
    if not (layout.bank_root / ".git").exists():
        return False
    return run_git(layout, ["rev-parse", "--abbrev-ref", "@{u}"]).returncode == 0


def run_remote_git(layout, arguments):
    """Run git in its own session, without a terminal or input, so that nothing can wait for a password."""
    command = ["git", *GIT_IDENTITY, "-c", "commit.gpgsign=false", "-C", str(layout.bank_root), *arguments]
    try:
        return subprocess.run(
            command, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL,
            start_new_session=True, timeout=REMOTE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 1, "", "the remote did not answer in time")


def pull_bank(layout, report):
    """Rebase the bank on its remote. Returns True when the pull worked."""
    before = run_git(layout, ["rev-parse", "@{u}"]).stdout
    result = run_remote_git(layout, ["pull", "--rebase", "-q"])
    if result.returncode != 0:
        run_git(layout, ["rebase", "--abort"])
        report.warn(f"memory bank: could not pull from the remote: {result.stderr.strip()}")
        return False
    if run_git(layout, ["rev-parse", "@{u}"]).stdout != before:
        report.change("memory bank: received changes from the remote")
    return True


def push_bank(layout, report):
    waiting = int(run_git(layout, ["rev-list", "--count", "@{u}..HEAD"]).stdout.strip() or 0)
    if not waiting:
        return
    result = run_remote_git(layout, ["push", "-q"])
    if result.returncode != 0:
        report.warn(f"memory bank: could not push to the remote: {result.stderr.strip()}")
        return
    report.change(f"memory bank: sent {waiting} commit(s) to the remote")


def sync_everywhere(layout):
    """Link the accounts on this machine, then exchange the bank with its remote when it has one."""
    report = sync_all(layout)
    if not bank_has_remote(layout):
        return report
    report.remote = True
    if pull_bank(layout, report):
        report.merge(sync_all(layout))
        push_bank(layout, report)
    return report


def safe_name(value):
    if not re.fullmatch(r"[\w.\-]+", value) or value.startswith(".."):
        raise ValueError(f"unsafe name: {value!r}")
    return value


def share_note(layout, account, slug, filename):
    if not layout.can_share():
        raise ValueError("sharing needs two accounts; only one was found")
    path = layout.memory_dir(account, safe_name(slug)) / safe_name(filename)
    if path.is_symlink() or not path.is_file():
        raise ValueError("only a local note file can be shared")
    path.write_text(set_scope_in_text(read_text(path), "shared"), encoding="utf-8")
    report = sync_all(layout)
    commit_bank(layout, f"share {slug}/{filename} from {account}", report)
    return report


def drop_links_to(layout, slug, filename):
    for account in layout.account_names():
        entry = layout.memory_dir(account, slug) / filename
        if points_into_bank(layout, entry):
            entry.unlink()


def drop_index_entry(memory_dir, filename):
    """Remove the lines that link to filename from the memory index. Returns True when the index changed."""
    index_path = memory_dir / INDEX_NAME
    if not index_path.is_file():
        return False
    current = read_text(index_path)
    updated = remove_entry_lines(current, filename)
    if updated == current:
        return False
    index_path.write_text(updated, encoding="utf-8")
    return True


def append_local_index_line(memory_dir, note_path):
    index_path = memory_dir / INDEX_NAME
    current = read_text(index_path) if index_path.exists() else ""
    separator = "" if not current or current.endswith("\n") else "\n"
    index_path.write_text(current + separator + index_line(note_path) + "\n", encoding="utf-8")


def unshare_note(layout, slug, filename, keep_account):
    slug = safe_name(slug)
    filename = safe_name(filename)
    if keep_account not in layout.account_names():
        raise ValueError(f"unknown account: {keep_account}")
    if slug == GENERIC_SLUG:
        raise ValueError("a generic note belongs to every project and cannot move to one account")
    bank_note = layout.bank_dir(slug) / filename
    if not bank_note.is_file():
        raise ValueError("note is not in the bank")
    destination = layout.memory_dir(keep_account, slug) / filename
    if destination.exists() and not destination.is_symlink():
        raise ValueError("the account already has a different local note with that name")
    unshared_text = set_scope_in_text(read_text(bank_note), None)
    drop_links_to(layout, slug, filename)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(unshared_text, encoding="utf-8")
    bank_note.unlink()
    append_local_index_line(destination.parent, destination)
    report = sync_all(layout)
    commit_bank(layout, f"unshare {slug}/{filename} to {keep_account}", report)
    return report


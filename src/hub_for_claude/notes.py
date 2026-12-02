"""Read and edit memory note files: YAML front matter plus a markdown body."""

import re
from dataclasses import dataclass

import yaml

FRONT_MATTER_PATTERN = re.compile(r"\A---\n(.*?)\n---[ \t]*\n?(.*)\Z", re.DOTALL)
SHARED_SCOPE = "shared"
DEFAULT_INDENT = "  "
TYPE_PREFIXES = ("feedback", "project", "reference", "user")


@dataclass
class ParsedText:
    front_matter: dict
    body: str
    valid: bool


def parse_text(text):
    match = FRONT_MATTER_PATTERN.match(text)
    if match is None:
        return ParsedText({}, text, False)
    try:
        loaded = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return ParsedText({}, match.group(2), False)
    front_matter = loaded if isinstance(loaded, dict) else {}
    return ParsedText(front_matter, match.group(2), bool(front_matter))


def metadata_of(front_matter):
    metadata = front_matter.get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def scope_of_text(text):
    return metadata_of(parse_text(text).front_matter).get("scope")


def is_shared_text(text):
    return scope_of_text(text) == SHARED_SCOPE


def read_text(path):
    return path.read_text(encoding="utf-8")


def is_shared_file(path):
    try:
        return is_shared_text(read_text(path))
    except (OSError, UnicodeDecodeError):
        return False


def type_of(front_matter, filename):
    declared = metadata_of(front_matter).get("type") or front_matter.get("type")
    if declared:
        return str(declared)
    prefix = re.split(r"[_-]", filename, maxsplit=1)[0]
    return prefix if prefix in TYPE_PREFIXES else "other"


def closing_line_index(lines):
    if not lines or lines[0].rstrip() != "---":
        return None
    closing = [index for index in range(1, len(lines)) if lines[index].rstrip() == "---"]
    return closing[0] if closing else None


def find_metadata_line(lines, closing):
    found = [index for index in range(1, closing) if lines[index].startswith("metadata:")]
    return found[0] if found else None


def children_end(lines, metadata_index, closing):
    end = metadata_index + 1
    while end < closing and lines[end].startswith((" ", "\t")):
        end += 1
    return end


def find_scope_line(lines, start, end):
    found = [index for index in range(start, end) if re.match(r"\s+scope:", lines[index])]
    return found[0] if found else None


def child_indent(lines, metadata_index, end):
    if end == metadata_index + 1:
        return DEFAULT_INDENT
    first_child = lines[metadata_index + 1]
    return first_child[: len(first_child) - len(first_child.lstrip())]


def insert_metadata_block(lines, closing, scope):
    if scope is not None:
        lines[closing:closing] = ["metadata:", f"{DEFAULT_INDENT}scope: {scope}"]
    return "\n".join(lines)


def edit_scope_line(lines, metadata_index, closing, scope):
    end = children_end(lines, metadata_index, closing)
    scope_index = find_scope_line(lines, metadata_index + 1, end)
    indent = child_indent(lines, metadata_index, end)
    if scope_index is None and scope is not None:
        lines.insert(end, f"{indent}scope: {scope}")
    if scope_index is not None and scope is None:
        del lines[scope_index]
    if scope_index is not None and scope is not None:
        lines[scope_index] = f"{indent}scope: {scope}"
    return "\n".join(lines)


def set_scope_in_text(text, scope):
    """Set metadata.scope in the front matter, or remove it when scope is None.

    Only the scope line changes; the rest of the file stays byte for byte.
    """
    lines = text.split("\n")
    closing = closing_line_index(lines)
    if closing is None:
        raise ValueError("note has no front matter")
    metadata_index = find_metadata_line(lines, closing)
    if metadata_index is None:
        return insert_metadata_block(lines, closing, scope)
    if lines[metadata_index].rstrip() != "metadata:":
        raise ValueError("metadata is not a block mapping")
    return edit_scope_line(lines, metadata_index, closing, scope)

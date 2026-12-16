"""File changes that a Bash command makes, read from the command text, for the IDE view.

Agents change files with shell commands more often than with the Edit tool. This module reads three
common forms, without running anything:

- `cat > file <<EOF ... EOF` (or `tee`): the heredoc body is the new content of the file.
- `sed -i 's/old/new/g' file`: each `s` command becomes a rule that the page applies line by line to
  the lines of the file that it knows. A rule is given as a JavaScript regular expression.
- `python3 - <<EOF ... EOF`: the script is parsed, not run. The `s.replace(old, new)` calls on text
  read from a file and written back become old/new pairs, like an Edit. A file written with fixed text
  becomes a write.

A change this module cannot follow (an address in sed, slicing in Python) is still listed, with
`partial` set, so the page can say that it shows only a part of the change.
"""

import ast
import posixpath
import re
import shlex
import textwrap

from hub_for_claude.workflows.activity_text import HEREDOC_START, cap, language_of

PAIR_LIMIT = 40
FUNCTION_DEPTH = 4
CD_TARGET = re.compile(r"(?:^|[;&|(]\s*)cd\s+(['\"]?)([^\s'\";&|)]+)\1")
CAT_TARGET = re.compile(r"\bcat\s*(?:<<-?\s*['\"]?\w+['\"]?\s*)?(>>?)\s*(['\"]?)([^\s'\";&|<>]+)\2")
TEE_TARGET = re.compile(r"\btee\s+(-a\s+)?(['\"]?)([^\s'\";&|<>]+)\2")
SHELL_BREAKS = {";", "&&", "||", "|", "&", "(", ")", ";;"}
POSIX_CLASSES = {
    "[:space:]": r"\s",
    "[:digit:]": r"\d",
    "[:alpha:]": "A-Za-z",
    "[:alnum:]": "A-Za-z0-9",
    "[:upper:]": "A-Z",
    "[:lower:]": "a-z",
    "[:blank:]": r" \t",
}
BASIC_SPECIALS = "(){}+?|"
WRITE_MODES = {"w": "write", "wt": "write", "w+": "write", "a": "append", "at": "append", "a+": "append"}


# ---------- where a command runs, and which heredocs it has ----------


def resolve_path(path, directory):
    if path.startswith("/") or not directory:
        return path
    return posixpath.normpath(posixpath.join(directory, path))


def directory_before(text):
    """The folder of the last absolute `cd` in the text, or "" when the command runs in the session folder."""
    targets = [found.group(2) for found in CD_TARGET.finditer(text)]
    absolute = [target for target in targets if target.startswith("/")]
    return absolute[-1].rstrip("/") if absolute else ""


def heredoc_blocks(command):
    """Every heredoc of the command: its start line, its body and the index of the start line."""
    lines = command.split("\n")
    blocks = []
    index = 0
    while index < len(lines):
        found = HEREDOC_START.search(lines[index])
        end = heredoc_end(lines, index, found.group(2)) if found else None
        if end is None:
            index += 1
            continue
        blocks.append({"head": lines[index], "body": "\n".join(lines[index + 1 : end]), "line": index})
        index = end + 1
    return blocks


def heredoc_end(lines, start, marker):
    for end in range(start + 1, len(lines)):
        if lines[end].strip() == marker:
            return end
    return None


def shell_lines(command):
    """The lines of the command outside the heredoc bodies, with backslash line breaks joined."""
    lines = command.split("\n")
    kept = []
    index = 0
    while index < len(lines):
        found = HEREDOC_START.search(lines[index])
        end = heredoc_end(lines, index, found.group(2)) if found else None
        kept.append(lines[index])
        index = end + 1 if end is not None else index + 1
    return "\n".join(kept).replace("\\\n", " ").split("\n")


def heredoc_target(head):
    """The file that `cat > file <<EOF` or `... <<EOF | tee file` writes, and whether it appends."""
    found = CAT_TARGET.search(head)
    if found:
        return found.group(3), "append" if found.group(1) == ">>" else "write"
    found = TEE_TARGET.search(head)
    if found:
        return found.group(3), "append" if found.group(1) else "write"
    return None


def is_python(head):
    return language_of(head.split("<<")[0]) == "python"


# ---------- cat and tee ----------


def heredoc_write(block, directory):
    target = heredoc_target(block["head"])
    if target is None:
        return None
    content, truncated = cap(block["body"])
    path = resolve_path(target[0], directory)
    return {"path": path, "type": target[1], "content": content, "truncated": truncated, "source": "heredoc"}


# ---------- sed ----------


def shell_words(line):
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return []


def shell_segments(words):
    segments = [[]]
    for word in words:
        if word in SHELL_BREAKS:
            segments.append([])
        else:
            segments[-1].append(word)
    return [segment for segment in segments if segment]


def sed_options(words):
    """The in-place flag, the extended flag, the scripts and the files of one sed command."""
    options = {"in_place": False, "extended": False, "scripts": [], "files": [], "script_file": False}
    index = 1
    while index < len(words):
        index = read_sed_word(words, index, options)
    if not options["scripts"] and options["files"]:
        options["scripts"].append(options["files"].pop(0))
    return options


def read_sed_word(words, index, options):
    word = words[index]
    if word in ("-e", "--expression") and index + 1 < len(words):
        options["scripts"].append(words[index + 1])
        return index + 2
    if word.startswith("--expression="):
        options["scripts"].append(word.split("=", 1)[1])
    elif word in ("-f", "--file") or word.startswith("--file="):
        options["script_file"] = True
    elif word.startswith("--in-place") or word.startswith("-i"):
        options["in_place"] = True
    elif word in ("--regexp-extended",):
        options["extended"] = True
    elif word.startswith("-") and len(word) > 1 and not word.startswith("--"):
        read_short_flags(word, options)
    elif not word.startswith("-"):
        options["files"].append(word)
    return index + 1


def read_short_flags(word, options):
    letters = word[1:]
    if "i" in letters:
        options["in_place"] = True
        letters = letters[: letters.index("i")]
    if "E" in letters or "r" in letters:
        options["extended"] = True


def read_sed_part(script, index, delimiter):
    """The text up to the next delimiter that has no backslash before it, and the index after it."""
    part = []
    while index < len(script):
        letter = script[index]
        if letter == "\\" and index + 1 < len(script):
            part.append(script[index : index + 2])
            index += 2
            continue
        if letter == delimiter:
            return "".join(part), index + 1
        part.append(letter)
        index += 1
    return None, index


def sed_commands(script):
    """The `s` commands of a sed script as (pattern, replacement, flags, delimiter); None for any other command."""
    commands = []
    index = 0
    while index < len(script):
        if script[index] in " \t\n;":
            index += 1
            continue
        if script[index] != "s" or index + 1 >= len(script):
            return None
        delimiter = script[index + 1]
        pattern, index = read_sed_part(script, index + 2, delimiter)
        replacement, index = read_sed_part(script, index, delimiter) if pattern is not None else (None, index)
        if replacement is None:
            return None
        flags_end = index
        while flags_end < len(script) and script[flags_end] not in ";\n }":
            flags_end += 1
        commands.append((pattern, replacement, script[index:flags_end].strip(), delimiter))
        index = flags_end
    return commands


def sed_escape(raw_letter, delimiter, extended):
    """A backslash and one letter of a sed pattern, in JavaScript regular expression syntax."""
    if raw_letter == delimiter:
        return re.escape(raw_letter)
    if not extended and raw_letter in BASIC_SPECIALS:
        return raw_letter
    if raw_letter in "<>":
        return r"\b"
    return "\\" + raw_letter


def sed_pattern(raw, delimiter, extended):
    parts = []
    index = 0
    while index < len(raw):
        letter = raw[index]
        if letter == "\\" and index + 1 < len(raw):
            parts.append(sed_escape(raw[index + 1], delimiter, extended))
            index += 2
            continue
        parts.append("\\" + letter if not extended and letter in BASIC_SPECIALS else letter)
        index += 1
    pattern = "".join(parts)
    for name, replacement in POSIX_CLASSES.items():
        pattern = pattern.replace(name, replacement)
    return pattern


def replacement_letter(letter):
    return "$$" if letter == "$" else letter


def sed_replacement(raw):
    """A sed replacement in JavaScript syntax: & becomes $&, \\1 becomes $1. None for GNU case changes."""
    parts = []
    index = 0
    while index < len(raw):
        letter = raw[index]
        if letter == "\\" and index + 1 < len(raw):
            escaped = raw[index + 1]
            if escaped in "ULEul":
                return None
            parts.append(escaped_replacement(escaped))
            index += 2
            continue
        parts.append("$&" if letter == "&" else replacement_letter(letter))
        index += 1
    return "".join(parts)


def escaped_replacement(letter):
    if letter == "0":
        return "$&"
    if letter.isdigit():
        return "$" + letter
    if letter == "n":
        return "\n"
    if letter == "t":
        return "\t"
    return replacement_letter(letter)


def sed_flags(flags):
    """The JavaScript flags for sed flags g, I and p; None for flags the page cannot copy, such as 2 or w."""
    javascript = ""
    for letter in flags:
        if letter == "g":
            javascript += "g"
        elif letter in "Ii":
            javascript += "i"
        elif letter not in "p1":
            return None
    return javascript


def sed_rule(command, extended):
    raw_pattern, raw_replacement, flags, delimiter = command
    pattern = sed_pattern(raw_pattern, delimiter, extended)
    replacement = sed_replacement(raw_replacement)
    javascript_flags = sed_flags(flags)
    if replacement is None or javascript_flags is None or not compiles(pattern):
        return None
    return {"find": pattern, "replace": replacement, "flags": javascript_flags}


def compiles(pattern):
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def sed_rules(options):
    """The rules of all scripts, and whether some part could not be read."""
    rules = []
    partial = options["script_file"]
    for script in options["scripts"]:
        commands = sed_commands(script)
        if commands is None:
            partial = True
            continue
        for command in commands:
            rule = sed_rule(command, options["extended"])
            partial = partial or rule is None
            rules += [rule] if rule else []
    return rules, partial


def sed_changes(words, directory):
    options = sed_options(words)
    if not options["in_place"]:
        return []
    rules, partial = sed_rules(options)
    return [
        {"path": resolve_path(path, directory), "type": "sed", "rules": rules, "partial": partial, "source": "sed"}
        for path in options["files"]
    ]


def next_directory(segment, directory):
    """The folder after this part of the command: an absolute `cd` changes it."""
    if segment[0] == "cd" and len(segment) > 1 and segment[1].startswith("/"):
        return segment[1].rstrip("/")
    return directory


def command_sed_changes(command):
    changes = []
    directory = ""
    for line in shell_lines(command):
        for segment in shell_segments(shell_words(line)):
            directory = next_directory(segment, directory)
            if posixpath.basename(segment[0]) == "sed":
                changes += sed_changes(segment, directory)
    return changes


# ---------- Python scripts ----------


class PythonScript(ast.NodeVisitor):
    """What a short Python script does to files: the replace pairs on text read from a file, and its writes."""

    def __init__(self):
        self.strings = {}
        self.paths = {}
        self.lists = {}
        self.contents = {}
        self.handles = {}
        self.functions = {}
        self.pairs = {}
        self.unknown = set()
        self.writes = []
        self.loop = None
        self.depth = 0

    # values

    def text(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return self.strings.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.text(node.left), self.text(node.right)
            return left + right if left is not None and right is not None else None
        if is_call_to(node, "dedent") and node.args:
            inner = self.text(node.args[0])
            return textwrap.dedent(inner) if inner is not None else None
        return None

    def path(self, node):
        if isinstance(node, ast.Name) and node.id in self.paths:
            return self.paths[node.id]
        if is_call_to(node, "Path") and len(node.args) == 1:
            return self.path(node.args[0])
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left, right = self.path(node.left), self.text(node.right)
            return posixpath.join(left, right) if left is not None and right is not None else None
        return self.text(node)

    def read_source(self, node):
        """The file that `open(p).read()`, `Path(p).read_text()` or `handle.read()` reads."""
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            return None
        target = node.func.value
        if node.func.attr == "read_text":
            return self.path(target)
        if node.func.attr != "read":
            return None
        if is_call_to(target, "open") and target.args and open_mode(target) == "r":
            return self.path(target.args[0])
        if isinstance(target, ast.Name) and target.id in self.handles:
            return self.handles[target.id][0]
        return None

    def content_key(self, node):
        """The file whose text this expression holds, or the name of its variable when no read was seen."""
        root = root_name(node)
        if root is None:
            return None
        return self.contents.get(root, "variable:" + root)

    # statements

    def visit_Assign(self, node):
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            self.remember(node.targets[0].id, node.value)
        self.generic_visit(node)

    def remember(self, name, value):
        if self.text(value) is not None:
            self.strings[name] = self.text(value)
        elif is_call_to(value, "Path") or isinstance(value, ast.BinOp) and self.path(value) is not None:
            self.paths[name] = self.path(value)
        elif isinstance(value, (ast.List, ast.Tuple)):
            self.lists[name] = value
        elif isinstance(value, ast.Name) and value.id in self.lists:
            self.lists[name] = self.lists[value.id]
        elif isinstance(value, ast.Name) and value.id in self.paths:
            self.paths[name] = self.paths[value.id]
        elif self.read_source(value) is not None:
            self.contents[name] = self.read_source(value)
        else:
            self.follow_content(name, value)

    def follow_content(self, name, value):
        """`t = s.replace(...)` holds the text of the file of `s`; any other change of that text is not followed."""
        key = self.content_key(value)
        if key is None or key.startswith("variable:"):
            return
        self.contents[name] = key
        if not is_replace_chain(value):
            self.unknown.add(key)

    def visit_With(self, node):
        for item in node.items:
            call = item.context_expr
            if is_call_to(call, "open") and call.args and isinstance(item.optional_vars, ast.Name):
                self.handles[item.optional_vars.id] = (self.path(call.args[0]), open_mode(call))
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        """A function is read where it is called, with its parameters bound to the values of the call."""
        self.functions[node.name] = node

    def call_function(self, definition, call):
        if self.depth >= FUNCTION_DEPTH:
            return
        names = [argument.arg for argument in definition.args.args]
        if definition.args.vararg is not None:
            names.append(definition.args.vararg.arg)
        saved = {name: self.forget(name) for name in names}
        self.bind_arguments(definition, call)
        self.depth += 1
        for statement in definition.body:
            self.visit(statement)
        self.depth -= 1
        for name, values in saved.items():
            self.restore(name, values)

    def bind_arguments(self, definition, call):
        names = [argument.arg for argument in definition.args.args]
        for name, value in zip(names, call.args):
            self.remember(name, value)
        for keyword in call.keywords:
            if keyword.arg in names:
                self.remember(keyword.arg, keyword.value)
        if definition.args.vararg is not None:
            self.lists[definition.args.vararg.arg] = ast.Tuple(elts=list(call.args[len(names) :]))

    def forget(self, name):
        return [store.pop(name, None) for store in self.stores()]

    def restore(self, name, values):
        for store, value in zip(self.stores(), values):
            store.pop(name, None)
            if value is not None:
                store[name] = value

    def stores(self):
        return (self.strings, self.paths, self.lists, self.contents)

    def visit_For(self, node):
        names = loop_names(node.target)
        rows = self.loop_rows(node.iter)
        outer = self.loop
        self.loop = (names, rows) if names and rows is not None else None
        self.generic_visit(node)
        self.loop = outer

    def loop_rows(self, node):
        if isinstance(node, ast.Name):
            node = self.lists.get(node.id)
        if not isinstance(node, (ast.List, ast.Tuple)):
            return None
        rows = [[self.text(item) for item in row.elts] for row in node.elts if isinstance(row, (ast.List, ast.Tuple))]
        return rows if len(rows) == len(node.elts) else None

    # calls

    def visit_Call(self, node):
        # The inner calls first: in s.replace(a, b).replace(c, d) the pair a, b comes first.
        self.generic_visit(node)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "replace" and len(node.args) >= 2:
            self.replace_call(node)
        elif isinstance(node.func, ast.Name) and node.func.id in self.functions:
            self.call_function(self.functions[node.func.id], node)
        elif isinstance(node.func, ast.Attribute) and node.func.attr in ("write", "write_text"):
            self.write_call(node)

    def replace_call(self, node):
        key = self.content_key(node.func.value)
        if key is None:
            return
        if self.replace_in_loop(key, node.args):
            return
        old, new = self.text(node.args[0]), self.text(node.args[1])
        if old is not None and new is not None:
            self.add_pair(key, old, new)
        else:
            self.unknown.add(key)

    def replace_in_loop(self, key, arguments):
        if self.loop is None or not all(isinstance(argument, ast.Name) for argument in arguments[:2]):
            return False
        names, rows = self.loop
        if arguments[0].id not in names or arguments[1].id not in names:
            return False
        for row in rows:
            old, new = row[names.index(arguments[0].id)], row[names.index(arguments[1].id)]
            self.add_pair(key, old, new) if old is not None and new is not None else self.unknown.add(key)
        return True

    def add_pair(self, key, old, new):
        self.pairs.setdefault(key, []).append({"old": cap(old)[0], "new": cap(new)[0]})

    def write_call(self, node):
        if not node.args:
            return
        target = self.write_target(node.func)
        if target is not None and target[0] is not None:
            value = node.args[0]
            keys = [self.content_key(value), "variable:" + str(root_name(value))]
            self.writes.append({"path": target[0], "mode": target[1], "content": self.text(value), "keys": keys})

    def write_target(self, function):
        holder = function.value
        if function.attr == "write_text":
            return self.path(holder), "write"
        if is_call_to(holder, "open") and holder.args:
            return self.path(holder.args[0]), WRITE_MODES.get(open_mode(holder))
        if isinstance(holder, ast.Name) and holder.id in self.handles:
            path, mode = self.handles[holder.id]
            return path, WRITE_MODES.get(mode)
        return None

    # result

    def changes(self, directory):
        changes = {}
        for write in self.writes:
            if write["mode"] is None:
                continue
            change = self.write_change(resolve_path(write["path"], directory), write)
            changes[change["path"]] = change
        return list(changes.values())

    def write_change(self, path, write):
        if write["content"] is not None:
            text, truncated = cap(write["content"])
            return {"path": path, "type": write["mode"], "content": text, "truncated": truncated, "source": "python"}
        keys = write["keys"]
        found = [pair for name in keys for pair in self.pairs.get(name, [])]
        partial = keys[0] is None or any(name in self.unknown for name in keys) or len(found) > PAIR_LIMIT
        pairs = found[:PAIR_LIMIT]
        return {"path": path, "type": "replace", "pairs": pairs, "partial": partial, "source": "python"}


def is_call_to(node, name):
    if not isinstance(node, ast.Call):
        return False
    function = node.func
    return (
        isinstance(function, ast.Name)
        and function.id == name
        or (isinstance(function, ast.Attribute) and function.attr == name)
    )


def open_mode(call):
    if len(call.args) > 1:
        mode = call.args[1]
    else:
        mode = next((keyword.value for keyword in call.keywords if keyword.arg == "mode"), None)
    if mode is None:
        return "r"
    return mode.value if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else ""


def root_name(node):
    """The variable at the start of `s.replace(a, b).replace(c, d)`: s."""
    while isinstance(node, (ast.Call, ast.Attribute, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def is_replace_chain(node):
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "replace":
        node = node.func.value
    return isinstance(node, ast.Name)


def loop_names(target):
    if isinstance(target, ast.Tuple) and all(isinstance(item, ast.Name) for item in target.elts):
        return [item.id for item in target.elts]
    return None


def python_changes(body, directory):
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return []
    script = PythonScript()
    script.visit(tree)
    return script.changes(directory)


# ---------- all changes of one command ----------


def heredoc_changes(command):
    changes = []
    lines = command.split("\n")
    for block in heredoc_blocks(command):
        directory = directory_before("\n".join(lines[: block["line"] + 1]))
        write = heredoc_write(block, directory)
        if write is not None:
            changes.append(write)
        elif is_python(block["head"]):
            changes += python_changes(block["body"], directory)
    return changes


def file_changes(command):
    """The files a Bash command changes, in the order the command changes them."""
    if not isinstance(command, str) or not command:
        return []
    return heredoc_changes(command) + command_sed_changes(command)

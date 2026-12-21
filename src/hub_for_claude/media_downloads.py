"""Find the files that a shell command downloads: `curl -o`, `curl -O`, `wget -O`, `wget -P` and `gh release download`.

The reader only reads the text of the command. The caller checks that each file still exists.
"""

import os
import re
import shlex
from pathlib import Path
from urllib.parse import urlparse

DOWNLOAD_COMMAND = re.compile(r"\b(?:curl|wget|gh\s+release\s+download)\b")
SEPARATOR_CHARACTERS = set("();<>|&")
IGNORED_OUTPUTS = ("-", "/dev/null")


def split_line(line):
    """The words of one line, split into one list for each simple command. A `#` is not a comment here."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    segments = [[]]
    for word in lexer:
        if set(word) <= SEPARATOR_CHARACTERS:
            segments.append([])
        else:
            segments[-1].append(word)
    return [segment for segment in segments if segment]


def split_line_safely(line):
    try:
        return split_line(line)
    except ValueError:
        return []


def split_segments(command):
    """Split a command into lists of words, one list for each simple command. A new line ends a command."""
    lines = command.replace("\\\n", " ").splitlines()
    return [segment for line in lines for segment in split_line_safely(line)]


def absolute(text, folder):
    """An absolute path for a word, or None when the word uses a variable or has no base folder."""
    if not text or "$" in text or "`" in text or text in IGNORED_OUTPUTS:
        return None
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        if not folder:
            return None
        path = Path(folder) / path
    return os.path.normpath(path)


def url_name(words):
    for word in reversed(words):
        if word.startswith(("http://", "https://", "ftp://")):
            return urlparse(word).path.rsplit("/", 1)[-1]
    return ""


def option_values(words, long_names, short_letter):
    """Every value of an option, such as `-o file`, `--output file` or `--output=file`."""
    values = []
    for position, word in enumerate(words):
        following = words[position + 1] if position + 1 < len(words) else None
        if word in long_names and following is not None:
            values.append(following)
        elif word.startswith("-") and not word.startswith("--") and word.endswith(short_letter) and following:
            values.append(following)
        else:
            values += [word.split("=", 1)[1] for name in long_names if word.startswith(name + "=")]
    return values


def has_flag(words, long_name, short_letter):
    for word in words:
        if word == long_name or (word.startswith("-") and not word.startswith("--") and word.endswith(short_letter)):
            return True
    return False


def curl_outputs(words, folder):
    names = option_values(words, ("--output",), "o")
    if not names and has_flag(words, "--remote-name", "O"):
        names = [url_name(words)]
    directories = option_values(words, ("--output-dir",), "\0")
    base = absolute(directories[0], folder) if directories else folder
    return [absolute(name, base) for name in names if name]


def wget_outputs(words, folder):
    names = option_values(words, ("--output-document",), "O")
    directories = option_values(words, ("--directory-prefix",), "P")
    base = absolute(directories[0], folder) if directories else folder
    if not names:
        names = [url_name(words)]
    return [absolute(name, base) for name in names if name]


def gh_outputs(words, folder):
    if words[1:3] != ["release", "download"]:
        return []
    names = option_values(words, ("--output",), "O")
    directories = option_values(words, ("--dir",), "D")
    base = absolute(directories[0], folder) if directories else folder
    return [absolute(name, base) for name in names]


OUTPUT_READERS = {"curl": curl_outputs, "wget": wget_outputs, "gh": gh_outputs}


def change_folder(words, folder):
    if words[0] == "cd" and len(words) == 2:
        return absolute(words[1], folder) or folder
    return folder


def segment_outputs(words, folder):
    program = os.path.basename(words[0])
    reader = OUTPUT_READERS.get(program)
    return reader(words, folder) if reader else []


def download_paths(command, folder):
    """Absolute paths that the command writes with a download program."""
    if not isinstance(command, str) or DOWNLOAD_COMMAND.search(command) is None:
        return []
    found = []
    for words in split_segments(command):
        found += segment_outputs(words, folder)
        folder = change_folder(words, folder)
    return [path for path in found if path]

"""Text helpers shared by the activity reader and the shell edit reader."""

import re
from pathlib import Path

TEXT_LIMIT = 20000
HEREDOC_START = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
LANGUAGE_WORDS = (
    ("python", "python"),
    ("node", "javascript"),
    ("psql", "sql"),
    ("sqlite3", "sql"),
    ("bash", "shell"),
    ("sh", "shell"),
)


def cap(text):
    text = text if isinstance(text, str) else ""
    if len(text) <= TEXT_LIMIT:
        return text, False
    return text[:TEXT_LIMIT], True


def language_of(path_or_line):
    suffix = Path(str(path_or_line).split()[0] if path_or_line else "").suffix.lstrip(".").lower()
    if suffix:
        return suffix
    words = re.findall(r"[A-Za-z0-9_.]+", str(path_or_line))
    for word, language in LANGUAGE_WORDS:
        if any(found == word or found.startswith(word + "3") for found in words):
            return language
    return ""

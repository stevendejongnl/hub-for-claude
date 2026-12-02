"""Hide secrets before configuration is shown in the interface."""

import re
from urllib.parse import urlsplit

SECRET_WORDS = re.compile(r"token|secret|password|passwd|api[-_]?key|bearer|authorization|credential", re.I)
LONG_VALUE = re.compile(r"^[A-Za-z0-9_\-./+=]{24,}$")
MASK = "***"


def looks_secret(text):
    return bool(SECRET_WORDS.search(text)) or bool(LONG_VALUE.match(text)) and "/" not in text


def redact_assignment(text):
    key, separator, value = text.partition("=")
    if separator and SECRET_WORDS.search(key):
        return f"{key}={MASK}"
    return text


def redact_arguments(arguments):
    shown = []
    hide_next = False
    for argument in arguments:
        text = str(argument)
        if hide_next:
            shown.append(MASK)
            hide_next = False
        elif text.startswith("-") and SECRET_WORDS.search(text) and "=" not in text:
            shown.append(text)
            hide_next = True
        elif text.startswith("-") or not looks_secret(text):
            shown.append(redact_assignment(text))
        else:
            shown.append(MASK)
    return shown


def redact_path(path):
    return "/".join(MASK if looks_secret(segment) else segment for segment in path.split("/"))


def redact_url(url):
    parts = urlsplit(str(url))
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{redact_path(parts.path)}" if host else MASK


def redact_command(command):
    words = str(command).split()
    return " ".join(redact_arguments(words[:1]) + redact_arguments(words[1:]))

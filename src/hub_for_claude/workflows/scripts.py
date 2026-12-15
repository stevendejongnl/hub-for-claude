"""The workflow script, written at launch. Its `export const meta = {...}` literal names the run and its phases."""

import re
from pathlib import Path

META_PATTERN = re.compile(r"export\s+const\s+meta\s*=\s*\{.*?\n\}", re.S)
NAME_PATTERN = re.compile(r"""\bname:\s*(['"])(.*?)\1""")
DESCRIPTION_PATTERN = re.compile(r"""\bdescription:\s*(['"])(.*?)\1""")
PHASE_PATTERN = re.compile(r"""\{\s*title:\s*(['"])(.*?)\1(?:\s*,\s*detail:\s*(['"])(.*?)\3)?""")


def script_meta(script):
    match = META_PATTERN.search(script or "")
    if not match:
        return None
    block = match.group(0)
    name = NAME_PATTERN.search(block)
    description = DESCRIPTION_PATTERN.search(block)
    phases = [{"title": found[1], "detail": found[3] or ""} for found in PHASE_PATTERN.findall(block)]
    return {
        "name": name.group(2) if name else "",
        "description": description.group(2) if description else "",
        "phases": phases,
    }


def read_script(session_directory, run_id):
    for path in sorted((Path(session_directory) / "workflows" / "scripts").glob(f"*{run_id}.js")):
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            continue
    return ""

"""Turn one or more memory notes into a Claude Code skill: <account>/skills/<name>/SKILL.md."""

import re

import yaml

from hub_for_claude import catalog, health
from hub_for_claude.notes import parse_text, read_text

NAME_PATTERN = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
MAXIMUM_NAME_LENGTH = 64
MAXIMUM_DESCRIPTION_LENGTH = 1024


def skill_name_from(text):
    """Make a valid skill name (lowercase words joined by hyphens) from any text."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words)[:MAXIMUM_NAME_LENGTH].strip("-")


def check_name(name):
    if not NAME_PATTERN.match(name) or len(name) > MAXIMUM_NAME_LENGTH:
        raise ValueError("skill name must be lowercase words joined by hyphens, 64 characters at most")


def read_parsed_notes(layout, references):
    parsed = []
    for account, slug, filename in references:
        path = catalog.resolve_path(layout, account, slug, filename)
        note = parse_text(read_text(path))
        title = str(note.front_matter.get("name") or path.stem)
        parsed.append({"title": title, "body": note.body, "path": str(path)})
    return parsed


def build_prompt(name, description, path, source_paths):
    """A prompt the user can paste into Claude Code, so Claude writes the skill from the notes itself."""
    sources = "\n".join(f"- {source}" for source in source_paths)
    return (
        "Make a Claude Code skill from these memory notes.\n\n"
        f"Notes:\n{sources}\n\n"
        f"Write the skill to: {path}\n"
        f"Skill name: {name}\n"
        f"Draft description: {description or '(write one)'}\n\n"
        "Steps:\n"
        "1. Read every note.\n"
        "2. Combine notes that overlap. Remove details that apply only once: dates, ticket keys, names of people.\n"
        "3. Write SKILL.md with front matter (name and description). "
        "The description must say when to use the skill, and start with \"Use when\".\n"
        "4. Write the body as short, direct instructions. Keep it under 200 lines.\n"
        "5. Show me the result and wait for my approval before you save the file.\n\n"
        "Rules: do not change or delete the notes. Do not overwrite an existing skill."
    )


def front_matter_text(name, description):
    dumped = yaml.safe_dump(
        {"name": name, "description": " ".join(description.split())}, sort_keys=False, allow_unicode=True, width=10_000
    )
    return f"---\n{dumped}---\n"


def build_skill_text(name, description, parsed_notes):
    sections = [f"## {note['title']}\n\n{note['body'].strip()}\n" for note in parsed_notes]
    heading = f"# {name}\n\n"
    return front_matter_text(name, description) + "\n" + heading + "\n".join(sections)


def target_path(layout, account, name):
    check_name(name)
    if account not in layout.account_names():
        raise ValueError(f"unknown account: {account}")
    return layout.account_dir(account) / "skills" / name / "SKILL.md"


def accounts_sharing_skills(layout, account):
    """Other accounts whose skills folder is the same folder (for example one linked folder for all)."""
    own = (layout.account_dir(account) / "skills").resolve()
    others = [name for name in layout.account_names() if name != account]
    return [name for name in others if (layout.account_dir(name) / "skills").resolve() == own]


def preview_skill(layout, account, name, description, references):
    if not references:
        raise ValueError("choose at least one note")
    path = target_path(layout, account, name)
    parsed_notes = read_parsed_notes(layout, references)
    text = build_skill_text(name, description, parsed_notes)
    hits = health.work_term_hits(text, health.load_work_terms(health.terms_file_path(layout)))
    shared_with = accounts_sharing_skills(layout, account)
    prompt = build_prompt(name, description, path, [note["path"] for note in parsed_notes])
    return {
        "text": text,
        "path": str(path),
        "exists": path.exists(),
        "shared_with": shared_with,
        "term_hits": hits,
        "prompt": prompt,
    }


def check_skill_text(name, text):
    parsed = parse_text(text)
    if not parsed.valid or parsed.front_matter.get("name") != name:
        raise ValueError("SKILL.md needs front matter with the same name as the skill")
    description = str(parsed.front_matter.get("description") or "")
    if not description.strip():
        raise ValueError("SKILL.md needs a description that says when to use the skill")
    if len(description) > MAXIMUM_DESCRIPTION_LENGTH:
        raise ValueError(f"description is longer than {MAXIMUM_DESCRIPTION_LENGTH} characters")


def create_skill(layout, account, name, text):
    """Write the skill. Never overwrites an existing skill. The source notes stay as they are."""
    path = target_path(layout, account, name)
    check_skill_text(name, text)
    if path.exists():
        raise ValueError(f"skill already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path

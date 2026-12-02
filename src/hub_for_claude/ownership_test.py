from hub_for_claude.ownership import load_rules, owner, project_accounts, rules_file_path

SLUG = "-srv-company-shop"


def project(servers=()):
    return {"slugs": [SLUG], "servers": list(servers)}


def sessions(layout, account):
    directory = layout.account_dir(account) / "projects" / SLUG
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "one.jsonl").write_text("{}")


def rules(layout, text):
    path = rules_file_path(layout)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return load_rules(path)


def test_an_empty_folder_does_not_tag_an_account(layout):
    (layout.account_dir("work") / "projects" / SLUG / "memory").mkdir(parents=True)
    sessions(layout, "personal")
    assert project_accounts(layout, project(), []) == ["personal"]


def test_a_rule_decides_and_old_sessions_do_not(layout):
    sessions(layout, "personal")
    sessions(layout, "work")
    assert project_accounts(layout, project(), rules(layout, "work /srv/company\n")) == ["work"]


def test_notes_in_the_other_account_stay_visible(layout, write_note):
    write_note("personal", SLUG, "feedback_style.md", "text")
    assert project_accounts(layout, project(), rules(layout, "work /srv/company\n")) == ["personal", "work"]


def test_the_closest_folder_wins(layout):
    found = rules(layout, "# comment\nwork /srv\npersonal /srv/company\nbroken\n")
    assert owner(found, [SLUG]) == "personal"
    assert owner(found, ["-srvother"]) is None

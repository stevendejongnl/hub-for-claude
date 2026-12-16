import re

from hub_for_claude.workflows.shell_edits import file_changes, sed_pattern, sed_replacement


def only(changes):
    assert len(changes) == 1
    return changes[0]


# ---------- cat and tee ----------


def test_cat_into_a_file_writes_the_heredoc_body():
    change = only(file_changes("cat > app/tool.py <<'EOF'\nprint('hi')\nEOF"))

    assert change["path"] == "app/tool.py"
    assert (change["type"], change["content"], change["truncated"], change["source"]) == (
        "write",
        "print('hi')",
        False,
        "heredoc",
    )


def test_cat_with_the_target_after_the_marker_and_two_arrows_appends():
    change = only(file_changes("cat <<EOF >> notes.txt\nline\nEOF"))

    assert (change["path"], change["type"], change["content"]) == ("notes.txt", "append", "line")


def test_tee_writes_its_file():
    change = only(file_changes("tee out.json <<'E' >/dev/null\n{}\nE"))

    assert (change["path"], change["type"]) == ("out.json", "write")


def test_a_cd_before_the_heredoc_makes_the_path_absolute():
    change = only(file_changes("cd /work/shop && cat > app/x.py <<'E'\nx = 1\nE"))

    assert change["path"] == "/work/shop/app/x.py"


def test_a_heredoc_into_a_program_writes_no_file():
    assert file_changes("psql <<'SQL'\nselect 1;\nSQL") == []


# ---------- sed ----------


def test_sed_in_place_gives_a_rule_per_file():
    changes = file_changes("sed -i 's/old/new/g' a.py b.py")

    assert [change["path"] for change in changes] == ["a.py", "b.py"]
    assert changes[0]["rules"] == [{"find": "old", "replace": "new", "flags": "g"}]
    assert changes[0]["partial"] is False


def test_sed_without_in_place_changes_nothing():
    assert file_changes("sed 's/a/b/' file.txt | head") == []


def test_sed_with_two_expressions_and_another_delimiter():
    change = only(file_changes("sed -i -e 's|a/b|c|' -e 's/x/y/I' f.txt"))

    assert change["rules"] == [
        {"find": "a/b", "replace": "c", "flags": ""},
        {"find": "x", "replace": "y", "flags": "i"},
    ]


def test_sed_runs_in_the_folder_of_the_cd_before_it():
    change = only(file_changes("cd /work/shop && sed -i 's/a/b/' app/x.py && uv run pytest"))

    assert change["path"] == "/work/shop/app/x.py"


def test_sed_with_an_address_is_partial():
    change = only(file_changes("sed -i '3d' f.txt"))

    assert change["rules"] == [] and change["partial"] is True


def test_sed_lines_inside_a_heredoc_body_are_not_commands():
    assert file_changes("cat > notes.md <<'E'\nsed -i 's/a/b/' f\nE")[0]["path"] == "notes.md"
    assert len(file_changes("cat > notes.md <<'E'\nsed -i 's/a/b/' f\nE")) == 1


def test_a_basic_sed_pattern_becomes_a_javascript_pattern():
    pattern = sed_pattern(r"^\(def \)\?run(x)\+[[:space:]]*$", "/", extended=False)

    assert pattern == r"^(def )?run\(x\)+[\s]*$"
    assert re.search(pattern, "def run(x))  ")


def test_an_extended_sed_pattern_keeps_its_groups():
    assert sed_pattern(r"(a|b)+\.py", "/", extended=True) == r"(a|b)+\.py"


def test_a_sed_replacement_becomes_a_javascript_replacement():
    assert sed_replacement(r"[&] \1\n$x") == "[$&] $1\n$$x"


def test_a_sed_case_change_is_not_copied():
    change = only(file_changes(r"sed -i 's/a/\U&/' f.txt"))

    assert change["rules"] == [] and change["partial"] is True


# ---------- Python scripts ----------


def python(body, head="python3 - <<'EOF'"):
    return file_changes(f"{head}\n{body}\nEOF")


def test_a_python_replace_script_gives_old_and_new_pairs():
    body = "p = 'app/x.py'\ns = open(p).read()\ns = s.replace('a = 1', 'a = 2')\nopen(p, 'w').write(s)"

    change = only(python(body))

    assert change == {
        "path": "app/x.py",
        "type": "replace",
        "pairs": [{"old": "a = 1", "new": "a = 2"}],
        "partial": False,
        "source": "python",
    }


def test_python_with_pathlib_and_a_replace_chain():
    body = (
        "from pathlib import Path\np = Path('app') / 'x.py'\ns = p.read_text()\n"
        "p.write_text(s.replace('a', 'b').replace('c', 'd'))"
    )

    change = only(python(body))

    assert change["path"] == "app/x.py"
    assert change["pairs"] == [{"old": "a", "new": "b"}, {"old": "c", "new": "d"}]


def test_python_replace_pairs_from_a_loop_over_a_list():
    body = (
        "p = 'x.py'\ns = open(p).read()\nreps = [('a', 'b'), ('c', 'd')]\n"
        "for old, new in reps:\n    assert s.count(old) == 1\n    s = s.replace(old, new)\nopen(p, 'w').write(s)"
    )

    assert only(python(body))["pairs"] == [{"old": "a", "new": "b"}, {"old": "c", "new": "d"}]


def test_python_replace_pairs_from_a_helper_function():
    body = (
        "from pathlib import Path\np = Path('x.py')\ns = p.read_text()\nold = 'module text'\n"
        "def swap(old, new):\n    global s\n    s = s.replace(old, new)\n"
        "swap('a', 'b')\nswap('''c\nd''', 'e')\np.write_text(s)"
    )

    change = only(python(body))

    assert change["pairs"] == [{"old": "a", "new": "b"}, {"old": "c\nd", "new": "e"}]
    assert change["partial"] is False


def test_a_helper_defined_before_the_read_still_counts():
    body = (
        "def swap(a, b):\n    global s\n    s = s.replace(a, b)\n"
        "p = 'x.py'\ns = open(p).read()\nswap('a', 'b')\nopen(p, 'w').write(s)"
    )

    assert only(python(body))["pairs"] == [{"old": "a", "new": "b"}]


def test_a_helper_with_the_path_and_a_list_of_pairs():
    body = (
        "def sub(p, pairs):\n    s=open(p).read()\n    for a,b in pairs:\n        assert a in s\n"
        "        s=s.replace(a,b)\n    open(p,'w').write(s)\n"
        "sub('app/one.py', [('a', 'b')])\nsub('app/two.py', [('c', 'd'), ('e', 'f')])"
    )

    changes = python(body)

    assert [(change["path"], change["pairs"]) for change in changes] == [
        ("app/one.py", [{"old": "a", "new": "b"}]),
        ("app/two.py", [{"old": "c", "new": "d"}, {"old": "e", "new": "f"}]),
    ]
    assert not any(change["partial"] for change in changes)


def test_a_helper_with_pairs_as_rest_arguments():
    body = (
        "def sub(p, *pairs):\n    s=open(p).read()\n    for a,b in pairs:\n        s=s.replace(a,b)\n"
        "    open(p,'w').write(s)\nsub('x.py', ('a', 'b'), ('c', 'd'))"
    )

    assert only(python(body))["pairs"] == [{"old": "a", "new": "b"}, {"old": "c", "new": "d"}]


def test_a_helper_with_one_pair_written_in_one_line():
    body = (
        "def sub(p,a,b):\n    s=open(p).read(); assert a in s; open(p,'w').write(s.replace(a,b))\nsub('x.py', 'a', 'b')"
    )

    assert only(python(body))["pairs"] == [{"old": "a", "new": "b"}]


def test_a_helper_that_calls_itself_stops():
    body = "def sub(p):\n    sub(p)\nsub('x.py')"

    assert python(body) == []


def test_python_with_a_with_block():
    body = (
        "with open('x.py') as f:\n    s = f.read()\ns = s.replace('a', 'b')\n"
        "with open('x.py', 'w') as f:\n    f.write(s)"
    )

    assert only(python(body))["pairs"] == [{"old": "a", "new": "b"}]


def test_python_slicing_makes_the_change_partial():
    body = "p = 'x.py'\ns = open(p).read()\ni = s.index('def')\ns = s[:i] + 'new'\nopen(p, 'w').write(s)"

    change = only(python(body))

    assert change["pairs"] == [] and change["partial"] is True


def test_python_writing_fixed_text_is_a_write():
    change = only(python("from pathlib import Path\nPath('a.txt').write_text('hello\\n')"))

    assert (change["type"], change["content"]) == ("write", "hello\n")


def test_python_that_only_reads_changes_nothing():
    assert python("print(open('x.py').read())") == []


def test_python_that_does_not_parse_changes_nothing():
    assert python("this is not python(") == []


def test_python_under_uv_run_counts_too():
    body = "s = open('x.py').read()\nopen('x.py', 'w').write(s.replace('a', 'b'))"

    assert only(python(body, head="uv run python - <<'EOF'"))["pairs"] == [{"old": "a", "new": "b"}]


def test_a_plain_command_changes_nothing():
    assert file_changes("uv run pytest -q") == []

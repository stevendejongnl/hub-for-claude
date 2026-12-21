from hub_for_claude.workflows.session_comments import (
    add_comment,
    comments_file,
    open_comments,
    read_comments,
    update_comment,
)

FIELDS = {"kind": "diff", "path": "app/orders.py", "line": 12, "context": "+ return total", "text": "Round to cents."}


def test_a_comment_is_saved_and_read_back(tmp_path):
    comment = add_comment(tmp_path, "abc", FIELDS, "/work/shop", now=100, new_id="c1")
    assert comment["id"] == "c1" and comment["resolved"] is False
    assert read_comments(tmp_path, "abc") == [comment]
    assert comments_file(tmp_path, "abc").parent.parent.name == "hub-for-claude"


def test_a_comment_without_text_or_with_an_unknown_kind_is_refused(tmp_path):
    assert add_comment(tmp_path, "abc", {**FIELDS, "text": "  "}, "/work/shop") is None
    assert add_comment(tmp_path, "abc", {**FIELDS, "kind": "file"}, "/work/shop") is None
    assert read_comments(tmp_path, "abc") == []


def test_an_unsafe_session_id_never_reaches_the_disk(tmp_path):
    assert comments_file(tmp_path, "../escape") is None
    assert add_comment(tmp_path, "../escape", FIELDS, "/work/shop") is None


def test_long_text_is_cut_and_a_bad_line_is_dropped(tmp_path):
    comment = add_comment(tmp_path, "abc", {**FIELDS, "text": "x" * 5000, "line": "12"}, "/work/shop")
    assert len(comment["text"]) == 2000
    assert comment["line"] is None


def test_resolving_and_removing(tmp_path):
    add_comment(tmp_path, "abc", FIELDS, "/work/shop", new_id="c1")
    assert update_comment(tmp_path, "abc", "c1", resolved=True)
    assert read_comments(tmp_path, "abc")[0]["resolved"] is True
    assert update_comment(tmp_path, "abc", "c1", remove=True)
    assert read_comments(tmp_path, "abc") == []
    assert not update_comment(tmp_path, "abc", "c1", resolved=True)


def test_open_comments_skip_resolved_and_filter_by_folder(tmp_path):
    add_comment(tmp_path, "one", FIELDS, "/work/shop", now=2, new_id="a")
    add_comment(tmp_path, "one", FIELDS, "/work/shop", now=3, new_id="b")
    add_comment(tmp_path, "two", FIELDS, "/work/blog", now=1, new_id="c")
    update_comment(tmp_path, "one", "b", resolved=True)
    assert [entry["id"] for entry in open_comments(tmp_path)] == ["c", "a"]
    assert [entry["id"] for entry in open_comments(tmp_path, "/work/shop")] == ["a"]
    assert open_comments(tmp_path, "/work/shop")[0]["session"] == "one"


def test_a_broken_file_reads_as_no_comments(tmp_path):
    path = comments_file(tmp_path, "abc")
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert read_comments(tmp_path, "abc") == []

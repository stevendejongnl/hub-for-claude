from hub_for_claude.media_downloads import download_paths

FOLDER = "/work/shop"


def test_curl_with_output_option():
    assert download_paths("curl -sSL -o out/page.html https://example.com/a", FOLDER) == ["/work/shop/out/page.html"]


def test_curl_with_long_output_and_joined_short_flags():
    assert download_paths("curl --output /tmp/a.zip https://x.test/a", FOLDER) == ["/tmp/a.zip"]
    assert download_paths("curl -fsSLo /tmp/b.zip https://x.test/b", FOLDER) == ["/tmp/b.zip"]


def test_curl_remote_name_uses_the_name_in_the_url():
    assert download_paths("curl -LO https://x.test/dir/report.pdf?v=2", FOLDER) == ["/work/shop/report.pdf"]


def test_wget_output_document_and_directory_prefix():
    assert download_paths("wget -O ~/pic.png https://x.test/a", FOLDER)[0].endswith("/pic.png")
    assert download_paths("wget -P /tmp/dl https://x.test/dir/file.tgz", FOLDER) == ["/tmp/dl/file.tgz"]
    assert download_paths("wget --output-document=a.txt https://x.test/a", FOLDER) == ["/work/shop/a.txt"]


def test_gh_release_download_with_output():
    assert download_paths("gh release download v1 --repo a/b -O tool.tgz", FOLDER) == ["/work/shop/tool.tgz"]
    assert download_paths("gh pr list", FOLDER) == []


def test_cd_before_the_download_changes_the_folder():
    assert download_paths("cd /srv && curl -o a.bin https://x.test/a", FOLDER) == ["/srv/a.bin"]


def test_variables_dev_null_and_plain_commands_are_skipped():
    assert download_paths("curl -o $HOME/a https://x.test", FOLDER) == []
    assert download_paths("curl -o /dev/null https://x.test", FOLDER) == []
    assert download_paths("ls -la", FOLDER) == []
    assert download_paths("curl -o 'broken", FOLDER) == []
    assert download_paths(None, FOLDER) == []


def test_new_lines_separate_commands_and_a_hash_is_not_a_comment():
    command = "mkdir -p out\ncd /tmp\ncurl -sL https://x.test/a -o a.png"
    assert download_paths(command, FOLDER) == ["/tmp/a.png"]
    assert download_paths("curl -O https://x.test/a.png\nwget -O b.png https://x.test/b", FOLDER) == [
        "/work/shop/a.png",
        "/work/shop/b.png",
    ]
    assert download_paths("curl -o a#1.png https://x.test/a", FOLDER) == ["/work/shop/a#1.png"]
    assert download_paths("curl -o a.png \\\n  https://x.test/a", FOLDER) == ["/work/shop/a.png"]

"""Take the screenshots in docs/ from the demo data.

    python examples/make_demo.py /tmp/hub-demo
    python examples/make_demo.py /tmp/hub-demo-1 --single
    HOME=/tmp/hub-demo/home/alex hub-for-claude --root /tmp/hub-demo/home/alex/.claude serve --no-open --port 8793
    HOME=/tmp/hub-demo-1/home/alex hub-for-claude --root /tmp/hub-demo-1/home/alex/.claude serve --no-open --port 8794
    python examples/capture_docs.py docs

It needs Playwright for Python, Pillow and a Chromium (set CHROMIUM if it is not /usr/bin/chromium).
The Remotes shot needs a hub that has fake claude.ai data. Pass --skip remotes to leave that one out.
"""

import argparse
import io
import os
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

MAIN = "http://127.0.0.1:8793/"
SINGLE = "http://127.0.0.1:8794/"
SIZE = {"width": 1568, "height": 754}
DELAY = (
    "(() => { const f = window.fetch; window.fetch = (u, o) => /\\/api\\/(notes|health|cleanup|inventory|projects|stats)/.test(String(u))"
    " ? new Promise(r => setTimeout(r, 6000)).then(() => f(u, o)) : f(u, o); })()"
)


class Shooter:
    def __init__(self, browser, folder):
        self.browser = browser
        self.folder = Path(folder)

    def open(self, url, theme, size=SIZE, scale=1, init=None):
        context = self.browser.new_context(viewport=size, device_scale_factor=scale)
        context.add_init_script(f'localStorage.setItem("hub-for-claude-theme", "{theme}"); sessionStorage.setItem("hub-for-claude-started", "yes");')
        if init:
            context.add_init_script(init)
        page = context.new_page()
        page.set_default_timeout(6000)
        page.goto(url)
        page.wait_for_timeout(2500)
        return page

    def save(self, page, name):
        path = self.folder / name
        if name.endswith(".png"):
            page.screenshot(path=str(path))
        else:
            page.screenshot(path=str(path), type="jpeg", quality=88)
        page.context.close()
        print("wrote", path)


def open_note(page, text="reference_old_setup"):
    page.click("#tab-notes")
    page.click(f".note-card:has-text('{text}')")
    page.wait_for_timeout(600)


def view(page, tab, wait=1500):
    page.click(f"#tab-{tab}")
    page.wait_for_timeout(wait)


def shoot_notes(shooter):
    page = shooter.open(MAIN + "#notes", "dark")
    open_note(page)
    shooter.save(page, "notes.jpg")


def shoot_single(shooter):
    page = shooter.open(SINGLE + "#notes", "dark")
    open_note(page)
    shooter.save(page, "single-account.jpg")


def shoot_projects(shooter):
    page = shooter.open(MAIN + "#projects", "light")
    shooter.save(page, "projects.jpg")


def shoot_file(shooter):
    page = shooter.open(MAIN + "#projects", "dark")
    page.click("#project-cards .note-card:has-text('shop')")
    page.wait_for_timeout(800)
    files = page.locator("#project-detail .note-card:has-text('CLAUDE.md'), #project-detail button:has-text('CLAUDE.md')")
    if files.count():
        files.first.click()
        page.wait_for_timeout(800)
    shooter.save(page, "file.jpg")


def shoot_simple(shooter, tab, name, theme):
    page = shooter.open(MAIN + f"#{tab}", theme)
    view(page, tab)
    shooter.save(page, name)


def shoot_sessions(shooter):
    page = shooter.open(MAIN + "#workflows", "light")
    page.wait_for_timeout(1500)
    shooter.save(page, "sessions.jpg")


def shoot_graph(shooter):
    page = shooter.open(MAIN + "#workflows", "light")
    page.click("#wf-tab-graph")
    page.wait_for_timeout(1500)
    shooter.save(page, "workflow-graph.jpg")


def shoot_code(shooter):
    page = shooter.open(MAIN + "#workflows", "light")
    page.click("#wf-tab-code")
    page.wait_for_timeout(2500)
    shooter.save(page, "code.jpg")


def shoot_files(shooter):
    page = shooter.open(MAIN + "#workflows", "light")
    page.click("#wf-tab-files")
    page.wait_for_selector("#wf-files-list .media-tile, #wf-files-list .media-card", timeout=15000)
    page.wait_for_timeout(1200)
    shooter.save(page, "session-files.jpg")


def shoot_media_preview(shooter):
    page = shooter.open(MAIN + "#media", "light", {"width": 1100, "height": 720})
    page.wait_for_selector("#media-gallery button", timeout=15000)
    page.click("#media-gallery button >> nth=2")
    page.wait_for_timeout(1000)
    shooter.save(page, "media-preview.jpg")


def shoot_tasks(shooter):
    page = shooter.open(MAIN + "#tasks", "light")
    view(page, "tasks")
    shooter.save(page, "tasks.jpg")


def shoot_remotes(shooter):
    page = shooter.open(MAIN + "#remotes", "light", {"width": 1100, "height": 720})
    view(page, "remotes", 2500)
    shooter.save(page, "remotes.jpg")


def shoot_media(shooter):
    page = shooter.open(MAIN + "#media", "light", {"width": 1400, "height": 760})
    view(page, "media", 3000)
    shooter.save(page, "media.jpg")


def shoot_new_session(shooter):
    page = shooter.open(MAIN + "#workflows", "light", {"width": 1280, "height": 800})
    page.click("#wf-new")
    page.fill("#launch-project-filter", "shop")
    page.wait_for_timeout(600)
    shooter.save(page, "new-session.jpg")


def shoot_launcher(shooter):
    page = shooter.open(MAIN + "#notes", "dark", {"width": 1568, "height": 708})
    page.keyboard.press("Control+k")
    page.keyboard.type("test")
    page.wait_for_timeout(800)
    shooter.save(page, "launcher.jpg")


def shoot_editor(shooter):
    page = shooter.open(MAIN + "#notes", "dark", SIZE)
    open_note(page, "feedback_run_tests_first")
    page.click("#detail .split-caret")
    page.wait_for_timeout(500)
    shooter.save(page, "open-in-editor.jpg")


def shoot_skill(shooter):
    page = shooter.open(MAIN + "#notes", "dark", SIZE)
    open_note(page, "feedback_run_tests_first")
    page.click("#detail button:has-text('Make skill')")
    page.wait_for_timeout(800)
    shooter.save(page, "skill.jpg")


def shoot_feedback(shooter):
    page = shooter.open(MAIN + "#notes", "dark")
    page.evaluate("document.getElementById('update-text').textContent = 'Version 0.12.0 is available (you have 0.11.0).'; document.getElementById('update-bar').hidden = false;")
    page.click("#feedback-button")
    page.wait_for_timeout(500)
    shooter.save(page, "update-and-feedback.jpg")


def shoot_app_window(shooter):
    page = shooter.open(MAIN + "#notes", "dark", {"width": 1256, "height": 933}, 1.5)
    open_note(page)
    shooter.save(page, "app-window.jpg")


def shoot_loading(shooter):
    """The splash screen on the left, the placeholders of the first view on the right."""
    splash = shooter.browser.new_context(viewport={"width": 646, "height": 360})
    splash.add_init_script('localStorage.setItem("hub-for-claude-theme", "dark");' + DELAY)
    page = splash.new_page()
    page.goto(MAIN + "#notes", wait_until="commit")
    page.wait_for_timeout(600)
    left = Image.open(io.BytesIO(page.screenshot()))
    splash.close()
    skeleton = shooter.open(MAIN + "#notes", "dark", {"width": 1292, "height": 720}, init=DELAY)
    skeleton.reload()
    skeleton.wait_for_timeout(1800)
    right = Image.open(io.BytesIO(skeleton.screenshot())).resize((646, 360))
    skeleton.context.close()
    sheet = Image.new("RGB", (1292, 360))
    sheet.paste(left, (0, 0))
    sheet.paste(right, (646, 0))
    sheet.save(shooter.folder / "loading.jpg", quality=88)
    print("wrote", shooter.folder / "loading.jpg")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--skip", action="append", default=[])
    arguments = parser.parse_args()
    shots = {
        "notes": shoot_notes, "single": shoot_single, "projects": shoot_projects, "file": shoot_file,
        "tools": lambda s: shoot_simple(s, "tools", "tools.jpg", "dark"),
        "cleanup": lambda s: shoot_simple(s, "cleanup", "cleanup.jpg", "dark"),
        "health": lambda s: shoot_simple(s, "health", "health.jpg", "dark"),
        "sessions": shoot_sessions, "graph": shoot_graph, "code": shoot_code, "tasks": shoot_tasks, "files": shoot_files, "media-preview": shoot_media_preview,
        "remotes": shoot_remotes, "media": shoot_media, "new-session": shoot_new_session, "launcher": shoot_launcher,
        "editor": shoot_editor, "skill": shoot_skill, "feedback": shoot_feedback, "app-window": shoot_app_window,
        "loading": shoot_loading,
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"), args=["--no-sandbox"])
        shooter = Shooter(browser, arguments.folder)
        for name, shoot in shots.items():
            if name not in arguments.skip:
                shoot(shooter)
        browser.close()


if __name__ == "__main__":
    sys.exit(main())

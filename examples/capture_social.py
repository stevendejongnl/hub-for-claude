"""Make docs/social-preview.png (1280 x 640): the title and the tagline on the left, a screenshot of the Notes view on the right.

    python examples/capture_social.py docs/notes.jpg docs/social-preview.png
"""

import base64
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGE = """<!doctype html><meta charset="utf-8"><style>
  html, body { margin: 0; width: 1280px; height: 640px; overflow: hidden; background: #f6f6f1; font-family: "Noto Sans", "DejaVu Sans", sans-serif; }
  .bar { position: absolute; left: 72px; top: 72px; width: 64px; height: 8px; border-radius: 4px; background: #3f5bc4; }
  h1 { position: absolute; left: 72px; top: 112px; margin: 0; font-size: 56px; line-height: 1.1; color: #22221f; }
  p { position: absolute; left: 72px; top: 202px; width: 420px; margin: 0; font-size: 36px; line-height: 1.02; color: #6b6b64; }
  img { position: absolute; left: 540px; top: 73px; width: 1568px; border-radius: 10px; box-shadow: 0 18px 50px rgba(0, 0, 0, 0.28); }
</style>
<div class="bar"></div><h1>Hub for Claude</h1>
<p>Browse and clean up your Claude Code notes, skills and tools, and watch your live and remote sessions.</p>
<img src="data:image/jpeg;base64,%s">"""


def main():
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    encoded = base64.b64encode(source.read_bytes()).decode()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"), args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 640})
        page.set_content(PAGE % encoded)
        page.wait_for_timeout(500)
        page.screenshot(path=str(target))
        browser.close()
    print("wrote", target)


if __name__ == "__main__":
    main()

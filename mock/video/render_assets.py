#!/usr/bin/env python3
"""
Render the video's text layers to transparent 1920x1080 PNGs with headless Chromium (Playwright).

    python3 render_assets.py OUT_DIR      -> OUT_DIR/text/<id>.png

Every id comes from scenes/text.html?list, so adding a caption there is all it takes.
"""
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
OUT = Path(sys.argv[1])
(OUT / "text").mkdir(parents=True, exist_ok=True)
URL = (HERE / "scenes" / "text.html").as_uri()

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.goto(URL + "?list")
    ids = re.search(r"<pre id=\"ids\">(.*?)</pre>", page.content(), re.S).group(1).split()
    for i in ids:
        page.goto(f"{URL}?id={i}")
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(60)
        page.screenshot(path=str(OUT / "text" / f"{i}.png"), omit_background=True)
    browser.close()
print(f"{len(ids)} text layers -> {OUT / 'text'}")

#!/usr/bin/env python3
"""
Screenshots of the demo server (README screenshots, and a quick look while building takes).

    ./venv/bin/python mock/demo/shoot.py OUT_DIR [--base http://127.0.0.1:4499] [route=name ...]

Signs in as the demo user, opens each route and saves OUT_DIR/<name>.png. Any API answer
>= 400 is printed, since an error toast in a screenshot is a bad screenshot.
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

USER, PASSWORD = "demo", "demo-password-1"
VIEW = {"width": 1440, "height": 810}
SCALE = 4 / 3  # 1920x1080 pixels


def login(page, base):
    for _ in range(3):
        page.goto(base + "/")
        page.wait_for_selector("input[type=password]")
        page.wait_for_timeout(500)  # let React wire the form up
        page.fill("input[type=text]", USER)
        page.fill("input[type=password]", PASSWORD)
        page.click("button[type=submit]")
        try:
            page.wait_for_selector("input[type=password]", state="detached", timeout=8000)
            break
        except Exception:  # noqa: BLE001 - try again
            continue
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(800)


def new_page(p, base, errors=None):
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport=VIEW, device_scale_factor=SCALE, color_scheme="dark")
    page = ctx.new_page()
    if errors is not None:
        page.on("response", lambda r: r.status >= 400 and "/api/" in r.url and errors.append(f"{r.status} {r.url}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
    login(page, base)
    return browser, page


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    base = "http://127.0.0.1:4499"
    shots = []
    for a in sys.argv[2:]:
        if a.startswith("--base="):
            base = a.split("=", 1)[1]
        elif "=" in a:
            shots.append(tuple(a.split("=", 1)))
    shots = shots or [("/", "downloads"), ("/vps/files", "vps"), ("/vps/transmission", "transmission"),
                      ("/files", "explorer"), ("/analytics", "analytics"), ("/settings", "settings")]
    errors = []
    with sync_playwright() as p:
        browser, page = new_page(p, base, errors)
        for route, name in shots:
            page.goto(base + route)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1500)
            page.screenshot(path=str(out / f"{name}.png"))
            print("shot", name)
        browser.close()
    for e in errors:
        print("!!", e)

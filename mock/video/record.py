#!/usr/bin/env python3
"""
Screen recordings of the DownLee demo server, one "take" per chapter of the video.

    ./venv/bin/python mock/video/record.py OUT_DIR [take ...] [--base http://127.0.0.1:4499]

Each take drives the real app in headless Chromium (1440x810 CSS px at 4/3 scale = 1920x1080)
and records it with the Chrome DevTools screencast: every painted frame as a JPEG plus its
timestamp, in OUT_DIR/<take>/ (index.json = [[seconds, file], ...]). compose.py plays them back at
real speed. Headless Chromium draws no mouse pointer, so a page script paints one (with a ripple
on each click) - the viewer can follow what is being clicked.

Start the demo server first (mock/demo/server.py); every take resets its live downloads.
"""
import base64
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "demo"))
from shoot import login, VIEW, SCALE  # noqa: E402

BASE = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--base=")), "http://127.0.0.1:4499")
OUT = Path(sys.argv[1])
WANT = [a for a in sys.argv[2:] if not a.startswith("--")]

CURSOR_JS = r"""
(() => {
  if (window.__demoCursor) return;
  window.__demoCursor = true;
  const add = () => {
    const c = document.createElement('div');
    c.id = '__cursor';
    c.innerHTML = `<svg width="26" height="26" viewBox="0 0 24 24"><path d="M4 2.5 L4 19 L8.6 14.9 L11.6 21.4 L14.4 20.1 L11.5 13.8 L17.6 13.6 Z"
      fill="#fff" stroke="#0b1220" stroke-width="1.4" stroke-linejoin="round"/></svg>`;
    Object.assign(c.style, {position: 'fixed', left: '-40px', top: '-40px', zIndex: 2147483647,
      pointerEvents: 'none', filter: 'drop-shadow(0 2px 4px rgba(0,0,0,.5))', transition: 'transform .12s'});
    document.documentElement.appendChild(c);
    addEventListener('mousemove', e => { c.style.left = e.clientX - 4 + 'px'; c.style.top = e.clientY - 3 + 'px'; }, true);
    addEventListener('mousedown', e => {
      c.style.transform = 'scale(.85)';
      const r = document.createElement('div');
      Object.assign(r.style, {position: 'fixed', left: e.clientX - 18 + 'px', top: e.clientY - 18 + 'px', width: '36px',
        height: '36px', borderRadius: '50%', border: '2px solid rgba(125,211,252,.9)', zIndex: 2147483646,
        pointerEvents: 'none', transition: 'transform .45s ease-out, opacity .45s ease-out'});
      document.documentElement.appendChild(r);
      requestAnimationFrame(() => { r.style.transform = 'scale(1.8)'; r.style.opacity = '0'; });
      setTimeout(() => r.remove(), 500);
    }, true);
    addEventListener('mouseup', () => { c.style.transform = ''; }, true);
  };
  if (document.documentElement) add(); else addEventListener('DOMContentLoaded', add);
})();
"""


class Rec:
    """A page plus its screencast recorder and a human-paced mouse."""

    def __init__(self, page, ctx, out):
        self.page, self.out = page, out
        self.cdp = ctx.new_cdp_session(page)
        self.frames, self.t0, self.mx, self.my = [], None, VIEW["width"] / 2, VIEW["height"] * 0.6
        self.cdp.on("Page.screencastFrame", self._frame)

    def _frame(self, p):
        ts = p["metadata"]["timestamp"]
        if self.t0 is None:
            self.t0 = ts
        name = f"{len(self.frames):05d}.jpg"
        (self.out / name).write_bytes(base64.b64decode(p["data"]))
        self.frames.append([round(ts - self.t0, 4), name])
        try:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
        except Exception:  # noqa: BLE001 - the session may be closing
            pass

    def start(self):
        self.out.mkdir(parents=True, exist_ok=True)
        for f in self.out.glob("*.jpg"):
            f.unlink()
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 1920,
                                                "maxHeight": 1080, "everyNthFrame": 1})
        self.page.mouse.move(self.mx, self.my)
        self.wait(0.1)

    def stop(self):
        self.wait(0.3)
        self.cdp.send("Page.stopScreencast")
        (self.out / "index.json").write_text(json.dumps(self.frames))
        dur = self.frames[-1][0] if self.frames else 0
        print(f"{self.out.name}: {len(self.frames)} frames, {dur:.1f}s")

    def wait(self, s):
        self.page.wait_for_timeout(int(s * 1000))

    def glide(self, x, y, dur=0.6):
        """Move the pointer like a hand would: eased, in real time."""
        x0, y0 = self.mx, self.my
        n = max(2, int(dur * 60))
        t_start = time.time()
        for i in range(1, n + 1):
            u = i / n
            e = 1 - (1 - u) ** 3 if u < 1 else 1
            self.page.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e + math.sin(u * math.pi) * -8)
            lag = t_start + dur * u - time.time()
            if lag > 0:
                self.page.wait_for_timeout(int(lag * 1000))
        self.mx, self.my = x, y

    def to(self, locator, dur=0.6, dx=0.5, dy=0.5):
        locator.wait_for(state="visible", timeout=10000)
        b = locator.bounding_box()
        self.glide(b["x"] + b["width"] * dx, b["y"] + b["height"] * dy, dur)
        return locator

    def click(self, locator, dur=0.6, pause=0.12, **kw):
        self.to(locator, dur, **kw)
        self.wait(pause)
        self.page.mouse.down()
        self.wait(0.07)
        self.page.mouse.up()

    def type(self, text, cps=22):
        for ch in text:
            self.page.keyboard.type(ch)
            self.page.wait_for_timeout(int(1000 / cps))

    def scroll(self, dy, dur=0.8, selector=None):
        """Smooth wheel scroll under the pointer."""
        n = max(1, int(dur * 30))
        for i in range(n):
            self.page.mouse.wheel(0, dy / n)
            self.page.wait_for_timeout(int(dur * 1000 / n))


def reset():
    try:
        urllib.request.urlopen(urllib.request.Request(BASE + "/demo/reset", method="POST"), timeout=5)
    except Exception as e:  # noqa: BLE001
        print("reset failed:", e)


# ----------------------------------------------------------------------------- takes
# Each take: (route to open before recording, function(rec)). Keep each under ~14 s.

def take_downloads(r):
    """The live list; pause a download and resume it (it waits its turn); a finished row's preview."""
    p = r.page
    r.wait(1.6)
    row = p.locator("div.relative.rounded-xl", has_text="Ridgeline - Full Documentary.mp4").first
    r.click(row.locator("button:has(svg.lucide-pause)").first, 0.8)
    r.wait(1.8)  # paused - and the queue starts the next waiting one in its slot
    r.click(row.locator("button:has(svg.lucide-play)").first, 0.6)
    r.wait(1.8)  # resumed: no free slot, so it joins the waiting list
    r.glide(1415, 300, 0.7)  # off the list: a row passing under a still pointer would pop its preview
    item = p.locator("text=Deep Zoom - Mandelbrot Odyssey.webm").first
    b = item.bounding_box()
    r.scroll(b["y"] - 560, 1.2)
    r.wait(0.3)
    r.to(item, 0.6)
    r.wait(3.2)  # the thumbnail carousel
    r.glide(1415, 200, 0.4)
    r.wait(0.6)

def take_addurl(r):
    """Paste a URL, see the formats, pick 4K, start it: one steady shot of the dialog."""
    p = r.page
    r.wait(0.3)
    r.click(p.locator("button:has(svg.lucide-plus)").last, 0.6)
    r.wait(0.5)
    box = p.locator("input[placeholder^='https://youtube.com']").first
    r.click(box, 0.4)
    r.type("https://youtu.be/glacier-lagoon", 26)
    r.wait(0.25)
    r.click(p.get_by_role("button", name="Check URL"), 0.4)
    r.wait(1.1)
    r.click(p.locator("text=2160p (4K)").first, 0.5)
    r.wait(0.5)
    r.click(p.get_by_role("button", name="Download").last, 0.5)
    r.wait(2.2)


def take_seedbox(r):
    """Seedbox usage + watched folders; pull a folder home; the two torrent clients; a torrent's files."""
    p = r.page
    r.wait(1.4)
    row = p.locator("div", has_text="Open.Source.Film.Festival.Shorts.2026").locator("button", has_text="Download").first
    r.click(row, 0.8)
    r.wait(2.0)  # the pull starts: live progress on the row
    r.click(p.get_by_text("Transmission (", exact=False).first, 0.7)
    r.wait(2.0)
    r.click(p.get_by_text("qBittorrent (", exact=False).first, 0.6)
    r.wait(1.4)
    r.click(p.get_by_text("Harbour Lights S01", exact=True).first, 0.7)
    r.wait(2.2)
    r.glide(900, 600, 0.8)
    r.wait(1.5)

def take_queue(r):
    """The waiting list: drag one to the front, stop everything, resume everything."""
    p = r.page
    r.wait(0.6)
    r.click(p.locator("[aria-label^='Download queue']").first, 0.8)
    r.wait(1.2)
    grip = p.locator("[aria-label^='Reorder Starfall']").first
    target = p.locator("[aria-label^='Reorder Fable']").first
    r.to(grip, 0.6)
    b = target.bounding_box()
    p.mouse.down()
    r.wait(0.15)
    r.glide(r.mx, r.my - 8, 0.15)
    r.glide(r.mx, b["y"] + 4, 0.9)
    r.wait(0.2)
    p.mouse.up()
    r.wait(1.2)
    r.click(p.get_by_role("button", name="Stop all").first, 0.7)
    r.wait(0.6)
    r.click(p.get_by_role("button", name="Stop all").last, 0.5)  # the inline confirm
    r.wait(2.0)
    r.click(p.get_by_role("button", name="Resume all").first, 0.7)
    r.wait(2.6)

def take_rename(r):
    p = r.page
    r.wait(1.0)
    r.glide(900, 500, 0.8)
    r.scroll(500, 1.2)
    r.wait(2.5)


def take_files(r):
    """Into a folder, grid view with contact sheets, select two videos, copy, paste on another disk."""
    p = r.page
    r.wait(0.6)
    r.click(p.locator("[data-path='/tmp/media/Videos']").first, 0.7)
    r.wait(1.0)
    grid = p.locator("button[title='Grid view']")
    if grid.count():
        r.click(grid.first, 0.6)
    r.wait(2.4)
    cells = p.locator("img.thumb-sheet")
    try:
        r.to(cells.nth(2), 0.7)
        r.wait(1.6)
    except Exception:  # noqa: BLE001
        r.wait(1.6)
    p.keyboard.down("Control")
    for name in ("Deep Zoom - Mandelbrot Odyssey.webm", "Neon Garden - Generative Art.webm"):
        r.click(p.locator(f"[data-path$='{name}']").first, 0.5)
        r.wait(0.25)
    p.keyboard.up("Control")
    r.wait(0.8)
    r.click(p.get_by_role("button", name="Copy").last, 0.7)
    r.wait(0.6)
    r.click(p.get_by_text("Backup", exact=True).first, 0.8)
    r.wait(1.2)
    r.click(p.get_by_role("button", name="Paste here").first, 0.7)
    r.wait(2.6)

def take_player(r):
    p = r.page
    r.wait(0.6)
    r.click(p.locator("[data-path$='The Glass Harbour (2024) 2160p.mkv']").first, 0.7)
    r.wait(1.6)
    sub = p.locator("select[aria-label='Subtitles']").first
    try:
        r.to(sub, 0.6)
        opts = sub.locator("option").all_inner_texts()
        pick = next((o for o in opts if "en" in o.lower() or "english" in o.lower()), opts[-1])
        sub.select_option(label=pick)
    except Exception as e:  # noqa: BLE001
        print("subs:", e)
    r.wait(2.4)
    r.click(p.locator("[aria-label='Video details']").first, 0.6)
    try:  # ffprobe runs live; hold until the panel has its details
        p.get_by_text("Reading the file", exact=False).wait_for(state="detached", timeout=30000)
    except Exception:  # noqa: BLE001
        pass
    r.wait(2.0)
    r.scroll(400, 1.0)
    r.wait(1.2)
    p.keyboard.press("Escape")
    r.wait(0.3)
    p.keyboard.press("Escape")
    r.wait(0.4)
    p.goto(p.url.split("/files")[0] + "/files?path=/tmp/media/Videos")
    r.wait(1.0)
    r.click(p.locator("[data-path$='Nebula Flight 360 VR.webm']").first, 0.7)
    r.wait(1.8)
    r.glide(720, 380, 0.5)
    p.mouse.down()
    r.glide(1000, 330, 1.4)
    r.glide(560, 420, 1.6)
    p.mouse.up()
    r.wait(1.0)


def take_insight(r):
    r.wait(1.8)
    r.glide(800, 500, 0.8)
    r.scroll(700, 1.4)
    r.wait(2.5)


TAKES = {
    "downloads": ("/", take_downloads),
    "addurl": ("/", take_addurl),
    "seedbox": ("/vps/files", take_seedbox),
    "queue": ("/", take_queue),
    "rename": ("/settings/renaming", take_rename),
    "files": ("/files?path=/tmp/media", take_files),
    "player": ("/files?path=/tmp/media/Movies", take_player),
    "insight": ("/analytics", take_insight),
}


def main():
    names = WANT or list(TAKES)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport=VIEW, device_scale_factor=SCALE, color_scheme="dark")
        ctx.add_init_script(CURSOR_JS)
        page = ctx.new_page()
        errors = []
        page.on("response", lambda resp: resp.status >= 400 and "/api/" in resp.url and errors.append(f"{resp.status} {resp.url}"))
        login(page, BASE)
        for name in names:
            route, fn = TAKES[name]
            reset()
            page.goto(BASE + route)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1200)
            rec = Rec(page, ctx, OUT / name)
            rec.start()
            try:
                fn(rec)
            except Exception as e:  # noqa: BLE001 - keep what was recorded, say what broke
                print(f"{name}: {e}")
                page.screenshot(path=str(OUT / f"{name}-error.png"))
            rec.stop()
            page.keyboard.press("Escape")
        browser.close()
    for e in errors:
        print("!!", e)


if __name__ == "__main__":
    main()

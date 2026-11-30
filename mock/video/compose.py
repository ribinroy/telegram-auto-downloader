#!/usr/bin/env python3
"""
DownLee product demo - frame compositor (adapted from the LumenPlay demo's).

Builds every frame (1920x1080, 30 fps) from:
  TAKES   screen recordings of the demo server (record.py): per take, the screencast frames
          and their timestamps, played back at real speed (or faster, per shot)
  ASSETS  text layers rendered by render_assets.py (headless Chromium, Manrope)
  the DownLee mark (frontend/public/logo.png)
and pipes them into ffmpeg together with the synthesized music (music.py).

    python3 compose.py TAKES ASSETS AUDIO.wav OUT.mp4 [--preview]   (--preview: 960x540, faster)
    python3 compose.py TAKES ASSETS AUDIO.wav OUT.png --still T      (one frame at T seconds)

Timeline: timeline.py, 120 BPM, one bar = 2.0 s; every scene starts on a bar line and every
shot change sits on the beat grid (see SCENES).
"""
import json
import math
import os
import subprocess
import sys
from bisect import bisect_right

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import timeline as TL

CAPS, ASSETS, MUSIC, OUT = sys.argv[1:5]
PREVIEW = "--preview" in sys.argv
W, H, FPS = 1920, 1080, 30
TOTAL = TL.TOTAL
B = TL.t  # bar (+ beat) -> seconds

# framed screen geometry (the TV picture sits above the caption block)
SW, SH = 1498, 842
SX, SY = (W - SW) // 2, 46
RADIUS = 26


# ----------------------------------------------------------------------------- helpers

def clamp(v, a=0.0, b=1.0):
    return max(a, min(b, v))


def ease(u):  # easeInOutCubic
    u = clamp(u)
    return 4 * u * u * u if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2


def ease_out(u):
    u = clamp(u)
    return 1 - (1 - u) ** 3


def ease_out5(u):  # easeOutQuint: fast start, long soft landing
    u = clamp(u)
    return 1 - (1 - u) ** 5


def seg(t, a, b):
    return clamp((t - a) / (b - a)) if b > a else float(t >= a)


_img = {}
_takes = {}
LOGO_PNG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "frontend", "public", "logo.png")


def take(name):
    """(timestamps, files) of a recorded take."""
    if name not in _takes:
        idx = json.load(open(f"{CAPS}/{name}/index.json"))
        _takes[name] = ([t for t, _ in idx], [f for _, f in idx])
    return _takes[name]


def take_frame(name, t):
    """The frame on screen at t seconds into a take (the screencast only sends changed frames)."""
    ts, files = take(name)
    i = max(0, bisect_right(ts, t) - 1)
    key = (name, files[i])
    if key not in _img:
        if len(_img) > 120:
            for k in [k for k in _img if isinstance(k, tuple)][:60]:
                del _img[k]
        _img[key] = Image.open(f"{CAPS}/{name}/{files[i]}").convert("RGB")
    return _img[key]


def cap(name):
    """A still: 'take@seconds'."""
    tk, at = name.split("@")
    return take_frame(tk, float(at))


_layer = {}
LPAD = 4  # transparent margin kept around each cropped text layer


def layer(name):
    """Text layer cropped to its content: (RGBA image, (x, y))."""
    if name not in _layer:
        im = Image.open(f"{ASSETS}/text/{name}.png").convert("RGBA")
        box = im.getbbox() or (0, 0, 1, 1)
        box = (max(0, box[0] - LPAD), max(0, box[1] - LPAD), min(W, box[2] + LPAD), min(H, box[3] + LPAD))
        _layer[name] = (im.crop(box), (box[0], box[1]))
    return _layer[name]


_logo = {}


def back_out(u, k=1.9):
    u = clamp(u)
    return 1 + (k + 1) * (u - 1) ** 3 + k * (u - 1) ** 2


def logo(i, s):
    """The DownLee mark, frame i (30 fps) of its entrance - a springy pop with a small turn -
    at s px. Returns an RGBA image s x s (transparent around the mark)."""
    if "base" not in _logo:
        im = Image.open(LOGO_PNG).convert("RGBA")
        im = im.crop(im.getbbox())
        side = int(max(im.size) * 1.25)
        sq = Image.new("RGBA", (side, side))
        sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        # a soft drop shadow, like the LumenPlay mark
        a = sq.getchannel("A").filter(ImageFilter.GaussianBlur(side / 40)).point(lambda v: v * 0.55)
        sh = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sh.putalpha(a)
        base = Image.new("RGBA", (side, side))
        base.alpha_composite(sh, (0, int(side * 0.03)))
        base.alpha_composite(sq)
        _logo["base"] = base
    u = clamp(i / 30 / 0.9)
    k = back_out(u)
    ang = (1 - ease_out(u)) * -14
    im = _logo["base"]
    size = max(2, int(s * (0.35 + 0.65 * k)))
    im = im.resize((size, size), Image.LANCZOS).rotate(ang, Image.BICUBIC)
    out = Image.new("RGBA", (s, s))
    out.alpha_composite(im, ((s - size) // 2, (s - size) // 2)) if size <= s else out.alpha_composite(
        im.crop(((size - s) // 2, (size - s) // 2, (size - s) // 2 + s, (size - s) // 2 + s)))
    return out


def put(canvas, im, xy, alpha=1.0):
    """Alpha-composite an RGBA image onto the RGB canvas with an extra opacity."""
    if alpha <= 0.003:
        return
    x, y = int(round(xy[0])), int(round(xy[1]))
    if alpha < 0.997:
        a = np.asarray(im.getchannel("A"), dtype=np.float32) * alpha
        im = im.copy()
        im.putalpha(Image.fromarray(a.astype(np.uint8)))
    canvas.paste(im, (x, y), im)


def text(canvas, name, alpha=1.0, dy=0.0, dx=0.0):
    im, (x, y) = layer(name)
    put(canvas, im, (x + dx, y + dy), alpha)


# ----------------------------------------------------------------------------- background

PALETTES = {  # ambient glow colours (each: list of (r,g,b)) + base
    "hook": ((6, 7, 14), [(70, 60, 160), (30, 80, 150), (120, 50, 120)]),
    "brand": ((5, 9, 18), [(30, 150, 230), (110, 200, 60), (20, 190, 190)]),   # the DownLee mark

    "setup": ((7, 7, 12), [(201, 137, 30), (120, 70, 40), (90, 60, 150)]),
    "browse": ((6, 7, 14), [(150, 50, 110), (40, 80, 170), (90, 60, 170)]),
    "play": ((5, 6, 12), [(255, 150, 70), (70, 60, 150), (40, 50, 120)]),
    "yours": ((5, 8, 14), [(30, 110, 160), (40, 150, 140), (80, 70, 170)]),
    "end": ((5, 9, 18), [(30, 150, 230), (110, 200, 60), (20, 190, 190)]),
}
PAL_TIMES = [(0, "hook"), (B(TL.LAGGY), "play"), (B(TL.SERVERS), "browse"), (B(TL.BRAND), "brand"),
             (B(TL.SIGNIN), "setup"), (B(TL.SUBS), "play"), (B(TL.DETAILS), "browse"), (B(TL.CONTROL), "yours"),
             (B(TL.END), "end")]
BW, BH = 192, 108
_gy, _gx = np.mgrid[0:BH, 0:BW].astype(np.float32)


def palette_at(t):
    cur = PAL_TIMES[0][1]
    for i, (pt, name) in enumerate(PAL_TIMES):
        if t >= pt:
            cur = name
            nxt = PAL_TIMES[i + 1] if i + 1 < len(PAL_TIMES) else None
    base, cols = PALETTES[cur]
    # cross-fade into the next palette during the last 1.2 s
    if nxt and t > nxt[0] - 1.2:
        u = ease(seg(t, nxt[0] - 1.2, nxt[0]))
        b2, c2 = PALETTES[nxt[1]]
        base = tuple(a + (b - a) * u for a, b in zip(base, b2))
        cols = [tuple(a + (b - a) * u for a, b in zip(c, d)) for c, d in zip(cols, c2)]
    return np.array(base, np.float32), [np.array(c, np.float32) for c in cols]


def background(t, strength=1.0):
    base, cols = palette_at(t)
    img = np.empty((BH, BW, 3), np.float32)
    img[:] = base
    for i, c in enumerate(cols):
        ang = t * (0.11 + 0.04 * i) + i * 2.1
        cx = BW * (0.5 + 0.38 * math.cos(ang))
        cy = BH * (0.45 + 0.35 * math.sin(ang * 1.3 + i))
        r = BW * (0.32 + 0.06 * math.sin(t * 0.3 + i))
        g = np.exp(-(((_gx - cx) ** 2 + (_gy - cy) ** 2) / (2 * r * r)))
        img += g[..., None] * c * (0.34 * strength)
    # vignette
    v = 1 - 0.45 * (((_gx - BW / 2) / BW) ** 2 * 2.2 + ((_gy - BH / 2) / BH) ** 2 * 2.2)
    img *= np.clip(v, 0.3, 1)[..., None]
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR)


# ----------------------------------------------------------------------------- framed screen

def round_mask(w, h, r):
    m = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), r * 2, fill=255)
    return m.resize((w, h), Image.LANCZOS)


BASE_MASK = round_mask(SW, SH, RADIUS)
PAD = 90
_sh = Image.new("L", (SW + PAD * 2, SH + PAD * 2), 0)
ImageDraw.Draw(_sh).rounded_rectangle((PAD, PAD + 18, PAD + SW, PAD + SH + 18), RADIUS, fill=210)
SHADOW = _sh.filter(ImageFilter.GaussianBlur(34))
RIM = Image.new("L", (SW, SH), 0)
ImageDraw.Draw(RIM).rounded_rectangle((0, 0, SW - 1, SH - 1), RADIUS, outline=255, width=2)
RIM = RIM.point(lambda v: v * 0.22)
_mask_cache = {}


def scaled(im, w, h):
    key = (id(im), w, h)
    if key not in _mask_cache:
        _mask_cache.clear() if len(_mask_cache) > 40 else None
        _mask_cache[key] = im.resize((w, h), Image.BILINEAR)
    return _mask_cache[key]


FULL = (0, 0, W, H)


def lerp_box(a, b, u):
    return tuple(x + (y - x) * u for x, y in zip(a, b))


def shot_pic(sh, t):
    """One shot's picture at local scene time t. A shot is (t0, take, src[, opts]): the take plays
    from `src` seconds at opts['speed'] (default 1); opts['crop'] is a 16:9 box (x, y, w, h) in
    the 1920x1080 recording to zoom into, and opts['crop_from'] (with opts['zoom'] seconds)
    eases into it from another box - a slow push-in on what matters (a dialog, a menu)."""
    t0, tk, src = sh[:3]
    o = sh[3] if len(sh) > 3 else {}
    lt = max(0.0, t - t0)
    im = take_frame(tk, src + lt * o.get("speed", 1.0))
    box = o.get("crop", FULL)
    if "crop_from" in o:
        box = lerp_box(o["crop_from"], box, ease(seg(lt, o.get("zoom_at", 0.0), o.get("zoom_at", 0.0) + o.get("zoom", 1.2))))
    if box != FULL:
        k = im.width / W  # boxes are in 1920x1080 terms; the screencast sends CSS-pixel frames
        x, y, w, h = (v * k for v in box)
        out = im.resize((SW, SH), Image.LANCZOS, box=(x, y, x + w, y + h))
        return out.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
    return im.resize((SW, SH), Image.LANCZOS)


def content(shots, t, fade=0.22):
    """The screen picture at local time t: crossfading on each shot change."""
    cur = 0
    for i, sh in enumerate(shots):
        if t >= sh[0]:
            cur = i
    a = shot_pic(shots[cur], t)
    if cur > 0:
        o = shots[cur][3] if len(shots[cur]) > 3 else {}
        f = o.get("fade", fade)
        u = seg(t, shots[cur][0], shots[cur][0] + f)
        if u < 1:
            a = Image.blend(shot_pic(shots[cur - 1], t), a, ease(u))
    return a


def draw_screen(canvas, pic, alpha=1.0, dx=0.0, dy=0.0, scale=1.0):
    if alpha <= 0.003:
        return
    w, h = int(SW * scale), int(SH * scale)
    x = int(SX + (SW - w) / 2 + dx)
    y = int(SY + (SH - h) / 2 + dy)
    if scale != 1.0:
        pic = pic.resize((w, h), Image.BILINEAR)
    mask = BASE_MASK if scale == 1.0 else scaled(BASE_MASK, w, h)
    sh = SHADOW if scale == 1.0 else scaled(SHADOW, int(SHADOW.width * scale), int(SHADOW.height * scale))
    if alpha < 0.997:
        mask = mask.point(lambda v: v * alpha)
        sh = sh.point(lambda v: v * alpha)
    canvas.paste((0, 0, 0), (int(x - PAD * scale), int(y - PAD * scale)), sh)
    canvas.paste(pic, (x, y), mask)
    rim = RIM if scale == 1.0 else scaled(RIM, w, h)
    if alpha < 0.997:
        rim = rim.point(lambda v: v * alpha)
    canvas.paste((255, 255, 255), (x, y), rim)


# ----------------------------------------------------------------------------- scenes

def put_scaled(canvas, name, cx, cy, s, alpha=1.0, halo=0.0):
    """Draw text layer `name` scaled by s (about its own centre) with its centre at (cx, cy).
    halo > 0 first lays a soft dark glow of the text under it (legible over a moving screen)."""
    im, _ = layer(name)
    w, h = max(1, round(im.width * s)), max(1, round(im.height * s))
    if halo > 0.01:
        key = f"halo_{name}"
        if key not in _layer:
            g = 60
            a = Image.new("L", (im.width + 2 * g, im.height + 2 * g), 0)
            a.paste(im.getchannel("A"), (g, g))
            a = a.filter(ImageFilter.GaussianBlur(26)).point(lambda v: min(255, v * 2.2))
            _layer[key] = (a, g)
        a, g = _layer[key]
        hw, hh = max(1, round(a.width * s)), max(1, round(a.height * s))
        a = a.resize((hw, hh), Image.BILINEAR).point(lambda v: v * 0.8 * halo)
        canvas.paste((4, 5, 10), (round(cx - hw / 2), round(cy - hh / 2 + 6 * s)), a)
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    put(canvas, im, (cx - w / 2, cy - h / 2), alpha)


def centre(name):
    im, (x, y) = layer(name)
    return x + im.width / 2, y + im.height / 2


class Framed:
    """A title-led screen scene (local time t from the scene start):

      0 .. INTRO     the question (`key`_big) shows big in the centre of the ambient background;
                     from ZOOM_AT the framed screen zooms in to its place while the question
                     glides down and shrinks into the caption title (`key`_title). Both land on
                     the next downbeat (t = INTRO).
      INTRO .. end   the screen holds still (no push-in) while its shots cross-fade; the chapter
                     eyebrow and the answer sit with the question under it.
      last 0.5 s     everything fades out, so the next question opens on a clean background.
    """

    def __init__(self, key, shots, fade=0.22):
        self.key, self.shots, self.fade = key, shots, fade

    def pic(self, t):
        return content(self.shots, max(0.0, t - TL.INTRO), self.fade)

    def draw_title(self, canvas, t, alpha):
        big, nat = f"{self.key}_big", f"{self.key}_title"
        if t >= TL.INTRO:
            text(canvas, nat, alpha)
            return
        a_in = ease_out(seg(t, 0.0, 0.35))
        m = seg(t, TL.ZOOM_AT, TL.INTRO)
        u = ease_out(m)  # leads the screen's zoom, so the title clears the picture quickly
        (bx, by), (nx, ny) = centre(big), centre(nat)
        s_end = (layer(nat)[0].width - 2 * LPAD) / (layer(big)[0].width - 2 * LPAD)
        s0 = 0.9 + 0.1 * a_in
        k = seg(t, TL.INTRO - 0.12, TL.INTRO)  # hand over to the native caption layer (no 1 px pop)
        put_scaled(canvas, big, bx + (nx - bx) * u, by + (1 - a_in) * 26 + (ny - by) * u,
                   s0 + (s_end - s0) * u, alpha * a_in * (1 - k), halo=alpha * math.sin(math.pi * m))
        if k > 0:
            text(canvas, nat, alpha * k)

    def draw(self, canvas, t, dur):
        out = 1 - ease(seg(t, dur - 0.5, dur))
        z = ease_out5(seg(t, TL.ZOOM_AT, TL.INTRO))
        if z > 0:
            draw_screen(canvas, self.pic(t), clamp(z * 1.6) * out, scale=(0.5 + 0.5 * z) * (1 - 0.04 * (1 - out)))
        self.draw_title(canvas, t, out)
        ei = ease_out(seg(t, TL.INTRO - 0.15, TL.INTRO + 0.3))
        text(canvas, f"{self.key}_eye", ei * out, dy=(1 - ei) * -10)
        si = ease_out(seg(t, TL.INTRO - 0.05, TL.INTRO + 0.5))
        text(canvas, f"{self.key}_sub", si * out, dy=(1 - si) * 16)


def scene_count_in(c, t, dur):
    """The count-in bar: faint, drifting app screens on the ambient background, gone by the
    first question."""
    for i, (name, ox, oy, sc, sp) in enumerate([("downloads@1.0", -160, 120, 0.42, 9), ("seedbox@5.0", 1180, 80, 0.38, -7),
                                               ("files@11.0", 300, 640, 0.36, 6)]):
        key = f"blur_{name}"
        if key not in _img:
            im = cap(name).resize((int(1920 * sc), int(1080 * sc)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(5))
            _img[key] = im
        im = _img[key]
        a = 0.18 * ease(seg(t, 0.0, 0.8)) * (1 - ease(seg(t, dur - 0.5, dur)))
        m = round_mask(im.width, im.height, 18).point(lambda v: v * a)
        c.paste(im, (int(ox + sp * t * 2), int(oy - 8 * t)), m)


def burst(c, t, strength):
    """A soft radial flash (impact on the beat)."""
    if strength <= 0.01:
        return
    yy, xx = np.mgrid[0:BH, 0:BW].astype(np.float32)
    g = np.exp(-(((xx - BW / 2) / (BW * 0.34)) ** 2 + ((yy - BH * 0.42) / (BH * 0.42)) ** 2))
    glow = Image.fromarray(np.clip(g * 255 * strength, 0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR)
    c.paste((235, 228, 255), (0, 0), glow)


def scene_brand(c, t, dur):
    burst(c, t, 0.55 * math.exp(-t * 2.2))
    li = (t - 0.05) * 30
    s = 520
    out = 1 - ease(seg(t, dur - 0.5, dur))
    if li > 0:
        put(c, logo(li, s), (W / 2 - s / 2, 380 - s / 2 - 22 * (1 - out)), out * clamp(li / 3 + 0.0001))
    wi = ease_out(seg(t, 1.25, 1.85))
    text(c, "brand_word", wi * out, dy=(1 - wi) * 28)
    si = ease_out(seg(t, 1.7, 2.3))
    text(c, "brand_sub", si * out, dy=(1 - si) * 20)


def scene_end(c, t, dur):
    burst(c, t, 0.5 * math.exp(-t * 2.0))
    li = (t - 0.1) * 30
    s = 540
    rise = ease(seg(t, 1.5, 2.3))
    if li > 0:
        put(c, logo(li, s), (W / 2 - s / 2, 330 - s / 2 - 30 * rise), clamp(li / 3))
    wi = ease_out(seg(t, 1.6, 2.2))
    text(c, "end_word", wi, dy=(1 - wi) * 26)
    ui = ease_out(seg(t, 2.2, 2.8))
    text(c, "end_url", ui, dy=(1 - ui) * 20)
    gi = ease_out(seg(t, 2.8, 3.4))
    text(c, "end_tag", gi, dy=(1 - gi) * 16)


PLAYER_SHOTS = [(0, "player", 17.6), (2.5, "player", 32.0), (5.0, "player", 47.0, {"speed": 3.0})]  # the 360 drag ran slow (software WebGL), so it plays 3x

# one entry per scene: (start, end, kind, payload). Every scene starts on a bar line; shot times
# inside a Framed scene count from the moment the screen has landed (one bar after the start) and
# sit on the beat grid (0.5 s).
F = Framed
DLG = (140, 70, 1640, 922)          # the add-URL dialog (it grows to ~86% of the height)
MODAL = (200, 30, 1520, 855)         # a centred modal (torrent details)
QUEUE = (230, 130, 1460, 821)        # the queue sheet
POPUP = (240, 60, 1440, 810)         # a row's thumbnail preview, low in the list
RULES = (440, 250, 1440, 810)        # the rename preview
SCENES = [
    (B(TL.COUNT_IN), B(TL.LAGGY), "count_in", None),
    # 01 everything: the live list, pause a download, resume it (it joins the waiting list),
    # then a finished row's preview
    (B(TL.LAGGY), B(TL.SERVERS), "framed", F("laggy", [
        (0, "downloads", 1.6), (5.6, "downloads", 14.2, {"crop_from": FULL, "crop": POPUP, "zoom_at": 0.3})])),
    # 02 links: paste, formats, pick 4K, it lands at the top of the list
    (B(TL.SERVERS), B(TL.BRAND), "framed", F("servers", [
        (0, "addurl", 2.6, {"crop": DLG, "speed": 1.5}), (3.9, "addurl", 8.6, {"crop": DLG}),
        (5.4, "addurl", 10.9)])),
    (B(TL.BRAND), B(TL.SIGNIN), "brand", None),
    # 03 seedbox: pull a folder home, Transmission, qBittorrent, a torrent's files
    (B(TL.SIGNIN), B(TL.SUBS), "framed", F("signin", [
        (0, "seedbox", 1.6), (5.0, "seedbox", 7.0), (8.5, "seedbox", 11.2),
        (9.8, "seedbox", 13.8, {"crop_from": FULL, "crop": MODAL, "zoom_at": 0.1})])),
    # 04 queue: the waiting list - drag one to the front, stop all, resume all
    (B(TL.SUBS), B(TL.DETAILS), "framed", F("subs", [
        (0, "queue", 2.6, {"crop_from": FULL, "crop": QUEUE, "zoom_at": 0.6, "zoom": 0.9}),
        (2.0, "queue", 7.2, {"crop": QUEUE, "speed": 1.3}),
        (5.0, "queue", 15.6, {"crop": QUEUE, "speed": 2.0}),
        (7.6, "queue", 24.8, {"crop": QUEUE})])),
    # 05 renaming: the rules and their effect on the library
    (B(TL.DETAILS), B(TL.LIBRARY), "framed", F("details", [
        (0, "rename", 0.2), (1.5, "rename", 3.6, {"crop_from": FULL, "crop": RULES, "zoom_at": 0.2})])),
    # 06 files: into a folder, contact sheets, select two videos, copy, paste on another disk
    (B(TL.LIBRARY), B(TL.CONTROL), "framed", F("library", [
        (0, "files", 1.2), (1.6, "files", 4.6), (4.4, "files", 10.0, {"speed": 1.5}),
        (7.2, "files", 14.4, {"speed": 2.2})])),
    # 07 player: subtitles, the details panel, a 360 video dragged around
    (B(TL.CONTROL), B(TL.SNOOZE), "framed", F("control", PLAYER_SHOTS)),
    # 08 insight
    (B(TL.SNOOZE), B(TL.END), "framed", F("snooze", [(0, "insight", 0.3), (3.0, "insight", 4.4)])),
    (B(TL.END), TOTAL, "end", None),
]


def frame(t):
    c = background(t)
    for start, end, kind, p in SCENES:
        if start <= t < end:
            lt, dur = t - start, end - start
            if kind == "count_in":
                scene_count_in(c, lt, dur)
            elif kind == "brand":
                scene_brand(c, lt, dur)
            elif kind == "end":
                scene_end(c, lt, dur)
            else:
                p.draw(c, lt, dur)
    # fade from / to black
    k = min(seg(t, 0, 0.6), 1 - seg(t, TOTAL - 1.0, TOTAL))
    if k < 1:
        c = Image.blend(Image.new("RGB", (W, H)), c, ease(k))
    return c


def encode_audio(path):
    """AAC-encode the soundtrack so its *decoded* peak lands at about -1 dBFS. AAC overshoots a
    -1 dBFS master by a varying 1-3 dB on transients, so: encode, decode, measure, correct (a few
    passes). The fade at the end stops a longer user track (MUSIC=...) from ending dead."""
    import os
    import tempfile
    out = os.path.join(tempfile.mkdtemp(), "audio.m4a")

    def enc(vol):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", MUSIC, "-vn",
                        "-af", f"volume={vol:.2f}dB,afade=t=out:st={TOTAL - 2.5}:d=2.5",
                        "-c:a", "aac", "-b:a", "192k", "-t", str(TOTAL), out], check=True)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-f", "f32le", "-"],
                             check=True, capture_output=True).stdout
        peak = 20 * math.log10(float(np.abs(np.frombuffer(raw, np.float32)).max()) + 1e-9)
        print(f"audio: volume {vol:+.2f} dB -> decoded peak {peak:+.2f} dBFS")
        return peak

    # the overshoot isn't linear in the gain, so: a few corrected passes, then keep the loudest
    # pass that stays at or under -0.9 dBFS
    vol, tried = -2.5, {}
    for _ in range(5):
        tried[vol] = enc(vol)
        if -1.5 <= tried[vol] <= -0.9:
            return out
        vol = round(vol + (-1.2 - tried[vol]) * 0.7, 2)
    ok = [v for v, p in tried.items() if p <= -0.9] or [min(tried) - 1.5]
    enc(max(ok))
    return out


def main():
    n = int(TOTAL * FPS)
    size = "960x540" if PREVIEW else f"{W}x{H}"
    audio = encode_audio(MUSIC)
    ff = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", size, "-r", str(FPS), "-i", "-",
        "-i", audio, "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "fast" if PREVIEW else "slow", "-crf", "24" if PREVIEW else "17",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "copy", "-t", str(TOTAL), OUT,
    ], stdin=subprocess.PIPE)
    for fi in range(n):
        t = fi / FPS
        im = frame(t)
        if PREVIEW:
            im = im.resize((960, 540), Image.BILINEAR)
        ff.stdin.write(im.tobytes())
        if fi % 150 == 0:
            print(f"{t:5.1f}s / {TOTAL}s", flush=True)
    ff.stdin.close()
    ff.wait()
    print("wrote", OUT)


if __name__ == "__main__":
    if "--still" in sys.argv:  # compose.py CAPS ASSETS MUSIC OUT.png --still T
        frame(float(sys.argv[sys.argv.index("--still") + 1])).save(OUT)
    else:
        main()
